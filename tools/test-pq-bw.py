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
import shutil
import socket
import subprocess
import tempfile
import threading
import time

CHAT = runpy.run_path(str(Path(__file__).with_name("test-varac-chat.py")))
PQ = runpy.run_path(str(Path(__file__).with_name("test-pq-chat.py")))
RATE = 48_000


def sha(path):
    with path.open("rb") as handle:
        digest = hashlib.sha256()
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
        return digest.hexdigest()


def station(stack, args, name, levels):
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
            match = re.search(r"(sent|accepted) DATA level (\d+)", line)
            if match:
                levels[name][match[1]] = max(levels[name][match[1]], int(match[2]))

    stack.callback(stop)
    ports = re.findall(r"127\.0\.0\.1:(\d+)", child.stdout.readline())
    if len(ports) != 3:
        raise RuntimeError(f"virtual BW{args.width} failed to start: {child.stderr.readline()}")
    threading.Thread(target=monitor, daemon=True).start()
    return list(map(int, ports))


def execute(args, stack, folder):
    calls = PQ["CALLS"][::-1] if args.reverse else PQ["CALLS"]
    levels = {name: {"sent": 0, "accepted": 0} for name in calls}
    ports = [station(stack, args, name, levels) for name in calls]
    sockets = [stack.enter_context(socket.create_connection(("127.0.0.1", port[2])))
               for port in ports]
    bursts = []
    lock = threading.Lock()
    stopping = threading.Event()

    def log(event, **extra):
        with lock:
            totals = [sum(count for src, count in bursts if src == i) for i in (0, 1)]
            print(json.dumps(dict(event=event, elapsed_s=round(time.monotonic() - start, 3),
                                  bursts=len(bursts), samples=totals, peak_logged_levels=levels,
                                  waveform_s=round(sum(totals) / RATE, 3), **extra)), flush=True)

    def relay(i):
        try:
            while not stopping.is_set():
                wave = CHAT["bench"].waveform(sockets[i])
                count = (len(wave) - 4) // 4
                if args.paced and stopping.wait(count / RATE):
                    return
                with lock:
                    bursts.append((i, count))
                    report = len(bursts) % 20 == 0
                sockets[1 - i].sendall(wave)
                if report:
                    log("progress")
        except (EOFError, OSError):
            if not stopping.is_set():
                log("relay_closed", source=calls[i])

    a, b = [CHAT["Chat"](stack, str(args.cli), name, port,
                         ["--pki", str(folder / (name + ".json")), "--bandwidth", str(args.width)])
            for name, port in zip(calls, ports)]
    b.enter("/listen on")
    b.expect("Listening enabled")
    start = time.monotonic()
    stack.callback(stopping.set)
    for index in (0, 1):
        threading.Thread(target=relay, args=(index,), daemon=True).start()
    log("start", caller=calls[0], width=args.width, paced=args.paced, rate=RATE)
    a.enter("/connect " + calls[1])
    try:
        for terminal, peer in ((a, calls[1]), (b, calls[0])):
            with terminal.changed:
                markers = [PQ["NOTICE"].encode(), b"authentication timed out",
                           b"Disconnected", b"Verification failed", b"Encryption failed", b"timed out ("]
                terminal.changed.wait_for(
                    lambda: terminal.eof or any(m in terminal.output for m in markers),
                    timeout=max(0, start + (1920 if args.paced else 450) - time.monotonic()))
                if markers[0] not in terminal.output:
                    reason = next((m.decode() for m in markers[1:] if m in terminal.output),
                                  "test deadline or client exited")
                    raise RuntimeError(reason)
            terminal.expect("Verified peer: " + peer)
            terminal.expect(PQ["NOTICE"])
        log("mutual_verification")
        if args.handshake_only:
            return
        exchange(args, folder, a, b, calls, log)
    except BaseException as error:
        log("failed", reason=str(error)[:100])
        raise
    finally:
        log("end")


def exchange(args, folder, a, b, calls, log):
    timeout = 1000 if args.paced else 300
    a.expect(f"connected {calls[1]} | listen off | verified, encrypted", seconds=timeout)
    for sender, receiver, name, line in (
            (a, b, calls[0], "First authenticated line"),
            (b, a, calls[1], "Signed reply"),
            (a, b, calls[0], "Maximum line " + "x" * (1024 - len("Maximum line ")))):
        sender.enter(line)
        seq = 2 if len(line) == 1024 else 1
        receiver.expect(f"<{name:9} |E> {line[:12]}", seconds=timeout)
        log("delivered", sender=name, length=len(line))
        sender.expect(f"Modem acknowledged queued text #{seq}", seconds=timeout)
        if name == calls[1] or seq == 2:
            receiver.expect("Peer received through #1", seconds=timeout)
        recipient = calls[1] if name == calls[0] else calls[0]
        proof = folder / f"{name}-{seq}.proof"
        receiver.enter("/proof " + str(proof))
        receiver.expect("Saved signed message")
        verified = json.loads(PQ["pki"](args.cli, "verify-chat", folder / (recipient + ".json"), proof))
        assert verified["verified_sender"] == name
        assert verified["message"]["text"] == line
        assert verified["message"]["sequence"] == seq
        if name == calls[1] or seq == 2:
            assert verified["message"]["through"] == 1
        if seq == 2:
            receiver.enter("/ack")
            receiver.expect("Receipt queued")
            sender.expect("Peer received through #2", seconds=timeout)
            log("confirmed", sender=name, sequence=seq)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("cli", "modem", "profile"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--width", type=int, choices=(500, 2300, 2750), default=500)
    parser.add_argument("--tone", type=Path, help="enable negotiated levels with this tone profile")
    parser.add_argument("--openssl", default="openssl")
    parser.add_argument("--reverse", action="store_true", help="BB2BB calls AA1AA")
    parser.add_argument("--paced", action="store_true", help="delay each burst by samples / 48000")
    parser.add_argument("--handshake-only", action="store_true")
    args = parser.parse_args()
    binary = shutil.which(args.openssl)
    if not __debug__ or not binary:
        parser.error("requires Python assertions and OpenSSL 3.5+")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="lw-bw-") as scratch:
        folder = Path(scratch).resolve() / "bench"
        PQ["issue"](folder, Path(binary).absolute())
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
    main()
