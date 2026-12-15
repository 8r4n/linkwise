#!/usr/bin/env python3
"""Check two strict chat clients over virtual BW500/2300/2750. See test-pq-bw.md."""

import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import runpy
import select
import shutil
import socket
import subprocess
import tempfile
import threading
import time

CHAT = runpy.run_path(str(Path(__file__).with_name("test-varac-chat.py")))
PQ = runpy.run_path(str(Path(__file__).with_name("test-pq-chat.py")))
RATE = 48_000
LINES = ("First authenticated line", "Signed reply", "Maximum line ".ljust(1024, "x"))

# (source, one-based burst ordinal) -> action. Count each direction separately.
SCHEDULES = {
    "clean": {},
    "loss": {(0, 5): "drop"},
    "burst": {(1, 5): "drop", (1, 6): "drop"},
    "replies": {(1, 8): "drop", (1, 9): "drop"},
    "pause": {(0, 5): "hold"},
}


class BenchFailure(RuntimeError):
    """A controlled reason safe to log without terminal contents or credentials."""


class Progress:
    """Report the harness wait separately from the modem's delivery verdict."""

    def __init__(self):
        self.phase = "handshake"
        self.sender = None
        self.sequence = None
        self.terminals = ()
        self.taps = ()
        self.failures = {}
        self.relay_closed = threading.Event()

    def modem_failure(self, name, line):
        # Never copy arbitrary modem diagnostics or terminal output to the log.
        reasons = ("virtual DATA delivery was not acknowledged",
                   "peer did not grant the transmit turn",
                   "peer refused the negotiated DATA retries")
        prefix, _, reason = line.strip().partition(" delivery failed: ")
        if re.fullmatch(r"Virtual BW(500|2300|2750)", prefix) and reason in reasons:
            self.failures[name] = line.strip()
        else:
            self.failures[name] = "other delivery failure"

    def check(self):
        if self.failures:
            raise BenchFailure("modem delivery failed")
        if self.relay_closed.is_set():
            raise BenchFailure("waveform relay closed")
        if any(tap.error is not None for tap in self.taps):
            raise BenchFailure("DATA relay failed")
        for term in self.terminals:
            with term.changed:
                if term.eof or term.process.poll() is not None:
                    raise BenchFailure("client exited")
                if any(marker in term.output for marker in
                       (b"Disconnected", b" disconnected", b"Delivery unconfirmed")):
                    raise BenchFailure("client disconnected")
                if any(marker in term.output for marker in
                       (b"Verification failed", b"Encryption failed", b"timed out")):
                    raise BenchFailure("client verification or delivery failed")

    def expect(self, terminal, text, phase, seconds=45):
        self.phase = phase
        deadline = time.monotonic() + seconds
        marker = text.encode()
        while True:
            # The other client, modem or relay may fail while this PTY is quiet.
            self.check()
            with terminal.changed:
                index = terminal.output.find(marker)
                if index >= 0:
                    del terminal.output[:index + len(marker)]
                    return
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise BenchFailure("terminal deadline expired")
                terminal.changed.wait(min(remaining, 0.1))


def data_offsets(taps):
    """Count bytes at the stream taps. Positive gaps do not imply data loss."""
    received = [len(tap.received) for tap in taps]
    sent = [len(tap.sent) for tap in taps]
    return dict(data_sent=sent, data_received=received,
                data_unreceived=[n - r for n, r in zip(sent, reversed(received))])


def high_water_kib(child):
    """Read Linux's process lifetime RSS high-water mark up to this milestone."""
    try:
        status = Path(f"/proc/{child.pid}/status").read_text()
    except OSError:
        return None
    match = re.search(r"^VmHWM:\s+(\d+) kB$", status, re.MULTILINE)
    return int(match[1]) if match else None


def cpu_seconds(child):
    """Sample Linux user and system CPU ticks, excluding other processes."""
    try:
        # Field 2 (comm) can contain spaces and parentheses. Fields 14 and 15
        # follow field 3 (state) by 11 and 12 positions respectively.
        fields = Path(f"/proc/{child.pid}/stat").read_bytes().rsplit(b")", 1)[1].split()
        return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return None


class DataTap:
    """Relay just one CLI's DATA socket, retaining bounded copies only in memory."""

    def __init__(self, stack, ports):
        self.sent = bytearray()
        self.received = bytearray()
        self.error = None
        server = stack.enter_context(socket.socket())
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        server.settimeout(10)
        self.ports = (ports[0], server.getsockname()[1])
        worker = threading.Thread(target=self.run, args=(server, ports[1]), daemon=True)
        worker.start()
        stack.callback(worker.join, timeout=6)

    def run(self, server, port):
        try:
            address = ("127.0.0.1", port)
            with server.accept()[0] as cli, socket.create_connection(address, timeout=5) as modem:
                cli.settimeout(5)
                while True:
                    for source in select.select([cli, modem], [], [])[0]:
                        data = source.recv(4096)
                        if not data:
                            self.error = EOFError("DATA closed")
                            return
                        capture, dest = ((self.sent, modem) if source is cli
                                         else (self.received, cli))
                        if len(capture) + len(data) > 65536:
                            raise RuntimeError("excessive test DATA")
                        capture.extend(data)
                        dest.sendall(data)
        except Exception as error:
            self.error = error

    def audit(self, peer):
        if self.error:
            raise self.error
        PQ["check_wire"](self.sent, LINES)
        assert self.sent == peer.received, "modem DATA changed or incomplete"


def sha(path):
    with path.open("rb") as handle:
        digest = hashlib.sha256()
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
        return digest.hexdigest()


def station(stack, args, name, levels, progress):
    mode = (["--serve-virtual-wide", name, str(args.width)] if args.width != 500
            else ["--serve-virtual-bw500", name, str(args.profile)])
    if args.tone:
        mode.extend(["--through-level", "13" if args.width == 500 else "14", str(args.tone)])
    child = subprocess.Popen([args.modem, *mode, "0", "0", "0"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def stop():
        child.terminate()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
        child.stdout.close()
        child.stderr.close()

    def monitor():
        for line in child.stderr:
            if " delivery failed: " in line:
                progress.modem_failure(name, line)
            match = re.search(r"(sent|accepted) DATA level (\d+)", line)
            if match:
                levels[name][match[1]] = max(levels[name][match[1]], int(match[2]))

    stack.callback(stop)
    ports = re.findall(r"127\.0\.0\.1:(\d+)", child.stdout.readline())
    if len(ports) != 3:
        raise BenchFailure("virtual modem failed to start")
    threading.Thread(target=monitor, daemon=True).start()
    return list(map(int, ports)), child


def execute(args, stack, folder):
    calls = PQ["CALLS"][::-1] if args.reverse else PQ["CALLS"]
    levels = {name: {"sent": 0, "accepted": 0} for name in calls}
    schedule = SCHEDULES[args.impairment]
    applied = set()
    progress = Progress()
    ports, modems = zip(*(station(stack, args, name, levels, progress) for name in calls))
    sockets = [stack.enter_context(socket.create_connection(("127.0.0.1", port[2])))
               for port in ports]
    bursts = []
    lock = threading.Lock()
    stopping = threading.Event()

    def log(event, **extra):
        with lock:
            if stopping.is_set() and event not in ("failed", "end"):
                return
            totals = [sum(count for src, count in bursts if src == i) for i in (0, 1)]
            record = dict(event=event, elapsed_s=round(time.monotonic() - start, 3),
                          bursts=len(bursts), samples=totals, peak_logged_levels=levels,
                          phase=progress.phase, phase_sender=progress.sender,
                          phase_sequence=progress.sequence, modem_failures=progress.failures.copy(),
                          waveform_s=round(sum(totals) / RATE, 3), **data_offsets(taps), **extra)
            if event != "burst":  # Avoid extra /proc reads in the timed relay.
                record.update(client_peak_kib=[high_water_kib(t.process) for t in (a, b)],
                              modem_peak_kib=[high_water_kib(m) for m in modems],
                              client_cpu_s=[cpu_seconds(t.process) for t in (a, b)],
                              modem_cpu_s=[cpu_seconds(m) for m in modems])
            print(json.dumps(record), flush=True)

    def relay(i):
        ordinal = 0
        try:
            while not stopping.is_set():
                wave = CHAT["bench"].waveform(sockets[i])
                ready = time.monotonic()
                count = (len(wave) - 4) // 4
                delay = count / RATE if args.paced else 0
                if delay and stopping.wait(delay):
                    return
                ordinal += 1
                action = schedule.get((i, ordinal))
                if action == "hold":
                    delay += 2.0
                    if stopping.wait(2.0):
                        return
                with lock:
                    if stopping.is_set():
                        return
                    bursts.append((i, count))
                    report = len(bursts) % 20 == 0
                if action:
                    log("impairment", source=calls[i], ordinal=ordinal, action=action,
                        burst_samples=count)
                    with lock:
                        applied.add((i, ordinal))
                dispatch = time.monotonic()
                if action != "drop":
                    sockets[1 - i].sendall(wave)
                if args.trace_bursts:
                    done = time.monotonic()
                    log("burst", source=calls[i], ordinal=ordinal, action=action or "forward",
                        burst_samples=count, ready_s=round(ready - start, 6),
                        dispatch_s=round(dispatch - start, 6), delay_s=round(delay, 6),
                        late_s=round(max(0, dispatch - ready - delay), 6),
                        send_s=round(done - dispatch, 6) if action != "drop" else None)
                if report and action != "drop":
                    log("progress")
        except (EOFError, OSError):
            if not stopping.is_set():
                progress.relay_closed.set()
                log("relay_closed", source=calls[i])

    taps = [DataTap(stack, port) for port in ports]
    a, b = [CHAT["Chat"](stack, str(args.cli), name, tap.ports,
                         ["--pki", str(folder / (name + ".json")), "--bandwidth", str(args.width)])
            for name, tap in zip(calls, taps)]
    progress.terminals = (a, b)
    progress.taps = taps
    b.enter("/listen on")
    progress.expect(b, "Listening enabled", "listen")
    progress.phase = "handshake"
    start = time.monotonic()
    stack.callback(stopping.set)
    for index in (0, 1):
        threading.Thread(target=relay, args=(index,), daemon=True).start()
    log("start", caller=calls[0], width=args.width, paced=args.paced, rate=RATE,
        impairment=args.impairment, trace_bursts=args.trace_bursts)
    a.enter("/connect " + calls[1])
    try:
        deadline = start + (1920 if args.paced else 450)
        for terminal, peer in ((a, calls[1]), (b, calls[0])):
            for marker in ("Verified peer: " + peer, PQ["NOTICE"]):
                progress.expect(terminal, marker, "handshake", deadline - time.monotonic())
        log("mutual_verification")
        if not args.handshake_only:
            exchange(args, folder, a, b, calls, log, progress)
        progress.phase, progress.sender, progress.sequence = "data_audit", None, None
        progress.check()
        for tap, peer in zip(taps, taps[::-1]):
            tap.audit(peer)
        log("data_checked")
        with lock:
            if applied != set(schedule):
                raise BenchFailure("requested impairment schedule incomplete")
    except BaseException as error:
        stopping.set()
        exposed = any(line.encode() in data for tap in taps for data in (tap.sent, tap.received)
                      for line in LINES)
        reason = str(error) if isinstance(error, BenchFailure) else type(error).__name__
        log("failed", reason=reason, literal_text_seen=exposed)
        raise
    finally:
        stopping.set()
        log("end")


def exchange(args, folder, a, b, calls, log, progress):
    timeout = 1000 if args.paced else 300
    expect = progress.expect
    expect(a, f"connected {calls[1]} | listen off | verified, encrypted", "connected", timeout)
    session = None
    for sender, receiver, name, line in (
            (a, b, calls[0], LINES[0]),
            (b, a, calls[1], LINES[1]),
            (a, b, calls[0], LINES[2])):
        seq = 2 if len(line) == 1024 else 1
        progress.sender, progress.sequence = name, seq
        progress.phase = "delivery"
        progress.check()
        sender.enter(line)
        expect(receiver, f"<{name:9} |E> {line[:12]}", "delivery", timeout)
        log("delivered", sender=name, length=len(line))
        expect(sender, f"Modem acknowledged queued text #{seq}", "modem_ack", timeout)
        log("modem_ack", sender=name, sequence=seq)
        if name == calls[1] or seq == 2:
            expect(receiver, "Peer received through #1", "piggyback_ack", timeout)
        recipient = calls[1] if name == calls[0] else calls[0]
        proof = folder / f"{name}-{seq}.proof"
        receiver.enter("/proof " + str(proof))
        expect(receiver, "Saved signed message", "message_proof")
        verified = json.loads(PQ["pki"](args.cli, "verify-chat", folder / (recipient + ".json"), proof))
        if session is None:
            session = verified["session"]
        assert verified["session"] == session and verified["kind"] == "message"
        assert verified["sender_is_caller"] is (name == calls[0])
        assert verified["verified_sender"] == name and verified["recipient"] == recipient
        assert verified["message"]["text"] == line
        assert verified["message"]["sequence"] == seq
        if name == calls[1] or seq == 2:
            assert verified["message"]["through"] == 1
        if seq == 2:
            receiver.enter("/ack")
            expect(receiver, "Receipt queued", "queue_receipt")
            log("receipt_queued", sender=recipient, sequence=seq)
            expect(sender, "Peer received through #2", "signed_receipt", timeout)
            log("confirmed", sender=name, sequence=seq)
            receipt = folder / "final.receipt"
            sender.enter("/receipt-proof " + str(receipt))
            expect(sender, "Saved signed receipt", "receipt_proof")
            ack = json.loads(PQ["pki"](args.cli, "verify-chat", folder / (name + ".json"), receipt))
            assert ack["session"] == session and ack["kind"] == "receipt"
            assert ack["verified_sender"] == recipient and ack["recipient"] == name
            assert not ack["sender_is_caller"] and ack["message"]["through"] == seq


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("cli", "modem", "profile"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--width", type=int, choices=(500, 2300, 2750), default=500)
    parser.add_argument("--tone", type=Path, help="enable negotiated levels with this tone profile")
    parser.add_argument("--openssl", default="openssl")
    parser.add_argument("--reverse", action="store_true", help="BB2BB calls AA1AA")
    parser.add_argument("--paced", action="store_true", help="delay each burst by samples / 48000")
    parser.add_argument("--impairment", choices=SCHEDULES, default="clean",
                        help="fixed virtual cable intervention (see test-pq-bw.md)")
    parser.add_argument("--handshake-only", action="store_true")
    parser.add_argument("--trace-bursts", action="store_true",
                        help="record per-burst relay and scheduling timings without payloads")
    args = parser.parse_args()
    binary = shutil.which(args.openssl)
    if not __debug__ or not binary:
        parser.error("requires Python assertions and OpenSSL 3.5+")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="lw-bw-") as scratch:
        folder = Path(scratch).resolve() / "bench"
        PQ["issue"](folder, Path(binary).absolute())
        PQ["enroll"](args.cli, folder)
        files = [args.cli, args.modem, *sorted(folder.glob("*.pem")), *sorted(folder.glob("*.crl"))]
        if args.width == 500:
            files.append(args.profile)
        if args.tone:
            files.append(args.tone)
        print(json.dumps(dict(event="fixtures", sha256={p.name: sha(p) for p in files})), flush=True)
        with ExitStack() as stack:
            execute(args, stack, folder)
        print(json.dumps(dict(event="pass", child_maxrss=resource.getrusage(
            resource.RUSAGE_CHILDREN).ru_maxrss)), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Shared PTY and fixture helpers can include message bytes or paths in errors.
        raise SystemExit(f"Virtual chat bench failed ({type(error).__name__})") from None
