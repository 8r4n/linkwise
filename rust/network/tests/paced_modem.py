"""Paced, radio-free calibration of the production BW500 and LWN1 paths.

Run through tests/modem.py --paced. Both services exchange complete length-prefixed
48 kHz PCM records. A record reaches its peer only after its sample duration has
elapsed on a monotonic clock. The route is an ideal isolated virtual cable.
It does not model RF, native audio presentation, propagation or shared-medium
collisions. Event logs disclose overlapping virtual output and pacing lateness.

The payload transfer, immediate LWN1 durable-hop acceptance, separately returned
BP destination receipt, and two-ended disconnect have separate observation times.
Receiver process completion is an upper bound on destination commit, observed by
10 ms polling. All attempts, including injected failure and recovery, are kept.
"""
import contextlib
import hashlib
import importlib.util
import json
import math
import os
import platform
import select
import socket
import struct
import subprocess
import threading
import time
from pathlib import Path

helper = Path(__file__).resolve().parents[3] / "tools/test-virtual-bw500.py"
spec = importlib.util.spec_from_file_location("bw500_fixture", helper)
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


class Events:
    def __init__(self, path):
        self.file = path.open("w")
        self.start = time.monotonic()
        self.lock = threading.Lock()
        self.rows = []

    def record(self, kind, **fields):
        with self.lock:
            row = dict(t_s=time.monotonic() - self.start, kind=kind, **fields)
            self.rows.append(row)
            self.file.write(json.dumps(row, sort_keys=True) + "\n")
            self.file.flush()
            return row

    def close(self):
        self.file.close()


class Commands:
    def __init__(self, stream, name, events):
        self.stream, self.name, self.events = stream, name, events
        self.rows = []
        self.condition = threading.Condition()
        self.closed = False
        self.thread = threading.Thread(target=self.read, daemon=True)
        self.thread.start()

    def read(self):
        pending = bytearray()
        try:
            while True:
                part = self.stream.recv(4096)
                if not part:
                    break
                pending.extend(part)
                while b"\r" in pending:
                    line, _, pending = pending.partition(b"\r")
                    text = line.decode("ascii", errors="replace")
                    row = self.events.record("command_rx", station=self.name, line=text)
                    with self.condition:
                        self.rows.append(row)
                        self.condition.notify_all()
        except OSError:
            pass
        finally:
            with self.condition:
                self.closed = True
                self.condition.notify_all()

    def wait(self, prefix, timeout, after=0):
        deadline = time.monotonic() + timeout
        with self.condition:
            while True:
                for row in self.rows[after:]:
                    if row["line"].startswith(prefix):
                        return row
                if self.closed:
                    raise RuntimeError(f"{self.name} command channel closed awaiting {prefix}")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"{self.name} did not report {prefix}")
                self.condition.wait(remaining)

    def command(self, text, timeout=10):
        with self.condition:
            after = len(self.rows)
        self.events.record("command_tx", station=self.name, line=text)
        self.stream.sendall(text.encode("ascii") + b"\r")
        return self.wait("OK", timeout, after)


class PacedLink:
    def __init__(self, a, b, events, root, attempt):
        self.events, self.stopped = events, threading.Event()
        self.attempt = attempt
        self.errors = []
        self.files = []
        self.threads = []
        for name, source, destination in [("A-B", a, b), ("B-A", b, a)]:
            path = root / f"{attempt}-{name}.pcm-records"
            output = path.open("wb")
            self.files.append((path, output))
            thread = threading.Thread(target=self.pump, args=(name, source, destination, output), daemon=True)
            self.threads.append(thread)
            thread.start()

    def pump(self, direction, source, destination, output):
        try:
            while not self.stopped.is_set():
                record = fixture.waveform(source)
                samples = struct.unpack(">I", record[:4])[0]
                duration = samples / 48000.0
                began = time.monotonic()
                self.events.record("waveform_start", attempt=self.attempt, direction=direction, samples=samples,
                                   start_s=began - self.events.start,
                                   scheduled_delivery_s=began + duration - self.events.start, duration_s=duration)
                output.write(record)
                output.flush()
                deadline = began + duration
                while time.monotonic() < deadline:
                    if self.stopped.wait(deadline - time.monotonic()):
                        return
                destination.sendall(record)
                self.events.record("waveform_delivered", attempt=self.attempt, direction=direction, samples=samples,
                                   duration_s=duration, pacing_late_s=max(0, time.monotonic() - deadline))
        except (OSError, EOFError) as error:
            if not self.stopped.is_set():
                self.errors.append(str(error))

    def close(self):
        self.stopped.set()
        for thread in self.threads:
            thread.join(timeout=2)
            if thread.is_alive():
                raise RuntimeError("paced waveform worker did not stop")
        for _, output in self.files:
            output.close()


class Pair:
    def __init__(self, stack, modem, profile, root, events):
        self.stack, self.events, self.root = stack, events, root
        self.processes, self.ports = [], []
        for name, call in [("A", "KN6MQS"), ("B", "0000")]:
            stderr = stack.enter_context((root / f"modem-{name}.stderr").open("wb"))
            process = subprocess.Popen([str(modem), "--serve-virtual-bw500", call, str(profile), "0", "0", "0"],
                                       stdout=subprocess.PIPE, stderr=stderr, text=True)
            self.processes.append(process)
            stack.callback(self.stop, process)
            line = process.stdout.readline()
            import re
            ports = re.findall(r"127\.0\.0\.1:(\d+)", line)
            if len(ports) != 3:
                raise RuntimeError("modem did not advertise three loopback ports")
            self.ports.append([int(port) for port in ports])
        self.sockets = []
        self.link = None

    @staticmethod
    def stop(process):
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        process.stdout.close()

    def attach(self, role, timeout, attempt):
        self.sockets = [[socket.create_connection(("127.0.0.1", port), timeout=timeout) for port in ports]
                        for ports in self.ports]
        for endpoint in self.sockets:
            for stream in endpoint:
                stream.settimeout(None)
        self.commands = [Commands(s[0], name, self.events) for s, name in zip(self.sockets, ["A", "B"])]
        self.link = PacedLink(self.sockets[0][2], self.sockets[1][2], self.events, self.root, attempt)
        caller, responder = (0, 1) if role == "caller" else (1, 0)
        calls = ["KN6MQS", "0000"]
        self.commands[responder].command("LISTEN ON")
        started = time.monotonic()
        self.setup_started = started
        self.events.record("setup_requested", attempt=attempt, sender_role=role)
        self.commands[caller].command(f"CONNECT {calls[caller]} {calls[responder]}")
        self.commands[caller].wait("CONNECTED ", timeout)
        self.commands[responder].wait("CONNECTED ", timeout)
        self.caller = caller
        return time.monotonic() - started

    def disconnect(self, timeout):
        markers = [len(commands.rows) for commands in self.commands]
        started = time.monotonic()
        self.events.record("teardown_requested")
        self.commands[self.caller].command("DISCONNECT")
        for commands, after in zip(self.commands, markers):
            commands.wait("DISCONNECTED", timeout, after)
        self.disconnected_at = time.monotonic()
        self.events.record("teardown_finished")
        return self.disconnected_at - started

    def detach(self):
        if self.link:
            self.link.stopped.set()
        for endpoint in self.sockets:
            for stream in endpoint:
                with contextlib.suppress(OSError):
                    stream.shutdown(socket.SHUT_RDWR)
                stream.close()
        if self.link:
            self.link.close()
            self.link = None
        for commands in getattr(self, "commands", []):
            commands.thread.join(timeout=2)
            if commands.thread.is_alive():
                raise RuntimeError("command transcript worker did not stop")
        self.sockets = []


class Proxy:
    """One application stream over a modem DATA socket, with joined workers."""
    def __init__(self, data, events, name, drop_after=None, expected_drop=None):
        self.data, self.events, self.name = data, events, name
        self.drop_after, self.sent = drop_after, 0
        self.expected_drop, self.dropped, self.error = expected_drop, bytearray(), None
        self.fault = threading.Event()
        self.stopped = threading.Event()
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(1)
        self.listener.settimeout(0.2)
        self.address = f"127.0.0.1:{self.listener.getsockname()[1]}"
        self.peer = None
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def pump(self, source, destination, outbound):
        try:
            while not self.stopped.is_set():
                if not select.select([source], [], [], 0.1)[0]:
                    continue
                chunk = source.recv(65536)
                if not chunk:
                    break
                self.events.record("application_bytes", channel=self.name,
                                   direction="to_modem" if outbound else "from_modem", hex=chunk.hex())
                if outbound and self.drop_after is not None:
                    allowed = max(0, self.drop_after - self.sent)
                    kept = chunk[:allowed]
                    if kept:
                        destination.sendall(kept)
                    self.sent += len(chunk)
                    if len(chunk) > allowed:
                        self.dropped.extend(chunk[allowed:])
                        if len(self.dropped) >= len(self.expected_drop):
                            if self.dropped != self.expected_drop:
                                self.error = "intercepted bytes did not match the expected durable SYNC proof"
                            self.events.record("fault_injected", fault="lost_sync", channel=self.name,
                                               bytes_dropped=len(self.dropped), hex=self.dropped.hex(),
                                               exact_sync=self.dropped == self.expected_drop)
                            self.fault.set()
                else:
                    destination.sendall(chunk)
        except OSError:
            pass
        finally:
            self.stopped.set()

    def serve(self):
        while not self.stopped.is_set():
            try:
                self.peer, _ = self.listener.accept()
                break
            except socket.timeout:
                continue
            except OSError:
                return
        if self.peer is None:
            return
        other = threading.Thread(target=self.pump, args=(self.data, self.peer, False), daemon=True)
        other.start()
        self.pump(self.peer, self.data, True)
        other.join(timeout=2)

    def close(self):
        self.stopped.set()
        self.listener.close()
        if self.peer:
            with contextlib.suppress(OSError):
                self.peer.shutdown(socket.SHUT_RDWR)
            self.peer.close()
        self.thread.join(timeout=3)
        if self.thread.is_alive():
            raise RuntimeError("application proxy did not stop")


def command(binary, *args):
    return subprocess.check_output([str(binary), *map(str, args)])


def transfer(binary, db_from, node_from, ident, db_to, node_to, pair, root, events, label,
             timeout, wire_bytes, wire_sha256, lost_sync=False):
    start = time.monotonic()
    events.record("transfer_started", label=label, bundle_bytes=wire_bytes)
    # Receiver returns one initial resume offset and one progress ACK per chunk.
    sync_offset = 4 * (1 + math.ceil(wire_bytes / 1024)) if lost_sync else None
    sender = Proxy(pair.sockets[0][1], events, label + "-source")
    receiver = Proxy(pair.sockets[1][1], events, label + "-destination", sync_offset,
                     b"SYNC" + wire_sha256.encode("ascii") if lost_sync else None)
    stdout = (root / f"{label}-receive.stdout").open("wb")
    recv_err = (root / f"{label}-receive.stderr").open("wb")
    send_err = (root / f"{label}-send.stderr").open("wb")
    recv = subprocess.Popen([str(binary), "receive-stream", str(db_to), node_to, receiver.address], stdout=stdout, stderr=recv_err)
    send = subprocess.Popen([str(binary), "send", str(db_from), node_from, ident, sender.address], stdout=subprocess.DEVNULL, stderr=send_err)
    received_at = None
    deadline = start + timeout
    injected = False
    try:
        while send.poll() is None:
            if recv.poll() is not None and received_at is None:
                received_at = time.monotonic()
            if receiver.fault.is_set():
                injected = True
                send.terminate()
                break
            if time.monotonic() >= deadline:
                raise TimeoutError(f"{label} transfer exceeded {timeout}s")
            time.sleep(0.01)
        send.wait(timeout=3)
        sender_finished = time.monotonic()
        recv.wait(timeout=10)
        if received_at is None:
            received_at = time.monotonic()
        result = dict(label=label, destination_s=received_at - start,
                      started_s=start - events.start,
                      hop_accept_s=sender_finished - start if send.returncode == 0 else None,
                      interrupted_s=sender_finished - start if injected else None, sender_exit=send.returncode,
                      receiver_exit=recv.returncode, fault_injected=injected)
        events.record("transfer_finished", **result)
        if receiver.error or recv.returncode != 0 or (not lost_sync and send.returncode != 0) or (lost_sync and (not injected or send.returncode == 0)):
            raise RuntimeError(f"{label} failed: {result}")
        return result
    finally:
        for process in (send, recv):
            if process.poll() is None:
                process.kill()
            process.wait()
        sender.close()
        receiver.close()
        for stream in (stdout, recv_err, send_err):
            stream.close()


def run(binary, modem, profile, root, payload_bytes=32, sender_role="caller", fault="clean",
        split="train", trial_id="trial", timeout=300):
    root.mkdir(parents=True, exist_ok=False)
    events = Events(root / "events.jsonl")
    result = dict(schema=1, trial_id=trial_id, split=split, sender_role=sender_role, fault=fault,
                  payload_bytes=payload_bytes, outcome="fail", attempts=0, paced=True, sample_rate_hz=48000,
                  modem_sha256=sha(modem), network_sha256=sha(binary), profile_sha256=sha(profile),
                  harness_sha256=sha(__file__), helper_sha256=sha(helper),
                  metadata=dict(platform=platform.platform(), machine=platform.machine(),
                                python=platform.python_version(), cpu_count=os.cpu_count(),
                                observation_poll_s=0.01))
    try:
        result["source_revision"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parents[3], text=True).strip()
        payload = bytes((i * 73 + payload_bytes) % 256 for i in range(payload_bytes))
        file = root / "payload.bin"
        file.write_bytes(payload)
        result["payload_sha256"] = sha(file)
        db_a, db_b = root / "A", root / "B"
        ident = command(binary, "submit", db_a, "A", "B", file, 3600).decode().strip()
        result["bundle_id"] = ident
        wire = command(binary, "export", db_a, "A", ident)
        (root / "payload-bundle.cbor").write_bytes(wire)
        result["bundle_bytes"] = len(wire)
        with contextlib.ExitStack() as stack:
            pair = Pair(stack, modem, profile, root, events)
            stack.callback(pair.detach)
            result["contact_attempts"] = 1
            result["setup_s"] = pair.attach(sender_role, timeout, "initial")
            contact_started = pair.setup_started
            payload_started = time.monotonic()
            if fault == "lost_sync":
                result["attempts"] += 1
                initial = transfer(binary, db_a, "A", ident, db_b, "B", pair, root, events,
                                   "interrupted", timeout, len(wire), hashlib.sha256(wire).hexdigest(), lost_sync=True)
                result["interrupted_attempt"] = initial
                assert command(binary, "read", db_b, "B", ident) == payload
                rows = json.loads(command(binary, "list", db_a, "A"))
                assert next(row for row in rows if row["id"] == ident)["state"] == "queued"
                events.record("interrupted_destination_commit_verified", bundle_id=ident)
                began = time.monotonic()
                pair.detach()
                result["contact_attempts"] += 1
                result["reconnect_setup_s"] = pair.attach(sender_role, timeout, "recovery")
                result["recovery_s"] = time.monotonic() - began
            else:
                initial = None
            result["attempts"] += 1
            transfer_result = transfer(binary, db_a, "A", ident, db_b, "B", pair, root, events,
                                       "payload", timeout, len(wire), hashlib.sha256(wire).hexdigest())
            result["transfer_s"] = transfer_result["hop_accept_s"]
            result["destination_commit_s"] = transfer_result["destination_s"]
            result["hop_accept_s"] = transfer_result["hop_accept_s"]
            result["exact_payload"] = command(binary, "read", db_b, "B", ident) == payload
            if not result["exact_payload"]:
                raise RuntimeError("destination payload mismatch")
            rows = json.loads(command(binary, "list", db_b, "B"))
            receipts = [row for row in rows if row["receipt"] and row["state"] == "queued"]
            if len(receipts) != 1:
                raise RuntimeError("destination did not queue exactly one receipt")
            receipt = receipts[0]
            receipt_wire = command(binary, "export", db_b, "B", receipt["id"])
            (root / "receipt-bundle.cbor").write_bytes(receipt_wire)
            result["receipt_bundle_bytes"] = len(receipt_wire)
            result["receipt_sha256"] = hashlib.sha256(receipt_wire).hexdigest()
            # The reverse application transfer uses the already established link.
            pair.sockets.reverse()
            try:
                returned = transfer(binary, db_b, "B", receipt["id"], db_a, "A", pair, root,
                                    events, "receipt", timeout, len(receipt_wire), hashlib.sha256(receipt_wire).hexdigest())
            finally:
                pair.sockets.reverse()
            rows = json.loads(command(binary, "list", db_a, "A"))
            source = next(row for row in rows if row["id"] == ident)
            source_receipt = next(row for row in rows if row["id"] == receipt["id"])
            result["exact_receipt"] = (source["confirmed"] and source["hash"] == result["payload_sha256"]
                                       and source_receipt["ingress"] == result["receipt_sha256"])
            result["receipt_id"] = receipt["id"]
            result["source_receipt_ingress_sha256"] = source_receipt["ingress"]
            result["receipt_from_payload_start_s"] = time.monotonic() - payload_started
            write_json(root / "source-final.json", rows)
            write_json(root / "destination-final.json", json.loads(command(binary, "list", db_b, "B")))
            if not result["exact_receipt"]:
                raise RuntimeError("source did not confirm the exact destination receipt")
            result["receipt_s"] = returned["hop_accept_s"]
            result["source_confirmation_s"] = returned["destination_s"]
            result["receipt_hop_accept_s"] = returned["hop_accept_s"]
            result["teardown_s"] = pair.disconnect(timeout)
            result["contact_total_s"] = pair.disconnected_at - contact_started
            result["session_overhead_s"] = result["contact_total_s"] - sum(
                result[key] for key in ("setup_s", "transfer_s", "receipt_s", "teardown_s"))
            result["outcome"] = "pass"
    except Exception as error:
        result["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        result["wall_s"] = time.monotonic() - events.start
        waves = [row for row in events.rows if row["kind"] == "waveform_delivered"]
        result["waveform_records"] = len(waves)
        result["waveform_sample_seconds"] = sum(row["duration_s"] for row in waves)
        result["max_pacing_late_s"] = max((row["pacing_late_s"] for row in waves), default=0)
        starts = [row for row in events.rows if row["kind"] == "waveform_start"]
        result["simultaneous_virtual_output_s"] = sum(
            max(0, min(a["scheduled_delivery_s"], b["scheduled_delivery_s"])
                - max(a["start_s"], b["start_s"]))
            for a in starts for b in starts
            if a["attempt"] == b["attempt"] and a["direction"] == "A-B" and b["direction"] == "B-A")
        result["waveform_events"] = "events.jsonl"
        result["waveform_files"] = {path.name: sha(path) for path in root.glob("*.pcm-records")}
        events.close()
        write_json(root / "result.json", result)
    return result
