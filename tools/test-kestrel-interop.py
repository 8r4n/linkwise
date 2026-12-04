#!/usr/bin/env python3
"""Exercise the real Kestrel VARA session engine and the Linkwise virtual cable."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import random
import re
import selectors
import socket
import subprocess
import sys
import time
from contextlib import ExitStack

ROOT = Path(__file__).resolve().parent.parent
REVISION = "f6b6cf4e07eac6f5d33b631b94b048847bac3658"
CALLER = "KN6MQS"
CALLED = "W1A"


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kestrel-checkout", type=Path, required=True,
                        help="separate hfmodem checkout at the pinned revision")
    parser.add_argument("--modem", type=Path, default=ROOT / "rust/target/release/linkwise-modemd")
    parser.add_argument("--bandwidth", type=int, choices=(500, 2300, 2750), required=True)
    parser.add_argument("--tone-profile", type=Path, required=True)
    parser.add_argument("--base-profile", type=Path, help="BW500 level-4 profile")
    parser.add_argument("--native-role", choices=("caller", "responder"), default="caller")
    parser.add_argument("--payload-bytes", type=int, default=14831)
    parser.add_argument("--timeout", type=float, default=120,
                        help="whole-session timeout in seconds")
    parser.add_argument("--output", type=Path, required=True, help="new directory for the evidence")
    parser.add_argument("--save-audio", action="store_true", help="keep every mono 48 kHz float32 burst")
    args = parser.parse_args()
    if args.bandwidth == 500 and not args.base_profile:
        parser.error("BW500 requires --base-profile")
    if not 1 <= args.payload_bytes <= 16384:
        parser.error("--payload-bytes must be in the native host queue range 1..16384")
    if not 0 < args.timeout < 3600:
        parser.error("--timeout must be positive and below one hour")
    return args


def load_reference(checkout):
    rev = subprocess.check_output(["git", "-C", str(checkout), "rev-parse", "HEAD"], text=True).strip()
    if rev != REVISION:
        raise ValueError(f"expected hfmodem {REVISION}, found {rev}")
    package_root = checkout.resolve() / "packages"
    sys.path[:0] = [str(package_root / name) for name in ("hfmodem", "hfhost", "creance")]
    from hfmodem.kestrel.vara import vara_arq
    if not Path(vara_arq.__file__).resolve().is_relative_to(package_root):
        raise RuntimeError("the session engine did not load from the chosen checkout")
    return vara_arq


def cable_helpers():
    path = ROOT / "tools/test-vara-interop.py"
    spec = importlib.util.spec_from_file_location("linkwise_interop", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Evidence:
    def __init__(self, output, log, save_audio):
        self.output = output
        self.log = log
        self.save_audio = save_audio
        self.start = time.monotonic()
        self.count = 0
        self.received = bytearray()
        self.kestrel_received_levels = []
        self.kestrel_connected = False
        self.native_connected = False
        self.native_disconnected = False
        self.native_buffer = None

    def event(self, event, **details):
        print(json.dumps({"seconds": round(time.monotonic() - self.start, 5),
                          "event": event, **details}), file=self.log, flush=True)

    def audio(self, sender, samples):
        self.count += 1
        pcm = samples.astype("<f4", copy=False).tobytes()
        name = f"{self.count:03d}-{sender}.f32"
        if self.save_audio:
            (self.output / name).write_bytes(pcm)
        self.event("audio", sender=sender, samples=len(samples),
                   sha256=hashlib.sha256(pcm).hexdigest(), file=name if self.save_audio else None)

    def native_line(self, message, bw):
        self.event("native_host", line=message)
        if message == f"CONNECTED {CALLER} {CALLED} {bw}":
            self.native_connected = True
        if message == "DISCONNECTED":
            self.native_disconnected = True
        if m := re.fullmatch(r"BUFFER (\d+)", message):
            self.native_buffer = int(m[1])


def reference_peer(ref, np, cable, audio, result, bandwidth, local):
    class Transport(ref.VaraIO):
        def tx(self, samples, *, marks=None):
            x = np.asarray(samples, dtype=np.float64)
            peak = np.max(np.abs(x), initial=0.0)
            if not len(x) or not np.isfinite(peak):
                raise ValueError("invalid Kestrel audio")
            if peak > 1:
                x = x * (0.6 / peak)
            wire = x.astype("<f4")
            result.audio("kestrel", wire)
            cable.write_pcm(audio, wire.tobytes())
            if marks is not None:
                for index in range(len(marks[0])):
                    marks[1](index)

        def data(self, payload):
            result.received.extend(payload)
            result.event("kestrel_data", count=len(payload))

        def bitrate(self, level, bps, tx):
            if not tx:
                result.kestrel_received_levels.append(int(level))
            result.event("kestrel_rate", level=int(level), bps=int(bps), transmitting=bool(tx))

        def connected(self, caller, called, bw):
            if (caller, called, int(bw)) != (CALLER, CALLED, bandwidth):
                raise ValueError(f"unexpected Kestrel connection {(caller, called, bw)}")
            result.kestrel_connected = True
            result.event("kestrel_connected", caller=caller, called=called, bandwidth=bandwidth)

        def log(self, message):
            result.event("kestrel_station", message=message)

    return ref.VaraStationHandshake([local], Transport(), bw=str(bandwidth),
                                    high_speed=True, compression="OFF")


def service_station(station, last_idle):
    now = time.monotonic()
    for due, action in [(station.intermediate_query_due_in, station.query_intermediate_answer),
                        (station.data_retry_due_in, station.retry_data_over),
                        (station.idle_poll_due_in, station.idle_keepalive)]:
        remaining = due()
        if remaining is not None and remaining <= 0:
            action()
            return now
    if now - last_idle >= 10:
        station.idle_keepalive()
        return now
    return last_idle


def run(args, ref, np, cable, stack, result):
    native_caller = args.native_role == "caller"
    max_level = 13 if args.bandwidth == 500 else 14
    native = CALLER if native_caller else CALLED
    mode = (["--serve-virtual-bw500", native, str(args.base_profile)] if args.bandwidth == 500
            else ["--serve-virtual-wide", native, str(args.bandwidth)])
    result.event("configuration", bandwidth=args.bandwidth, native_role=args.native_role,
                 native_sha256=cable.file_sha256(args.modem),
                 tone_profile_sha256=cable.file_sha256(args.tone_profile),
                 base_profile_sha256=(cable.file_sha256(args.base_profile)
                                      if args.bandwidth == 500 else None),
                 source_seed=3492, payload_bytes=args.payload_bytes, kestrel_revision=REVISION)
    proc = subprocess.Popen([str(args.modem.resolve()), *mode, "--through-level", str(max_level),
                             str(args.tone_profile), "0", "0", "0"], stdout=subprocess.PIPE,
                            stderr=stack.enter_context((args.output / "native.stderr").open("w")),
                            text=True)
    stack.callback(proc.stdout.close)
    stack.callback(cable.stop, proc)
    startup = proc.stdout.readline()
    result.event("startup", native=startup.strip(), revision=REVISION)
    ports = re.findall(r"127\.0\.0\.1:(\d+)", startup)
    if len(ports) != 3:
        raise RuntimeError(f"missing native loopback sockets: {startup!r}")
    cmd, data, audio = [stack.enter_context(socket.create_connection(("127.0.0.1", int(p)), 10))
                        for p in ports]
    selector = stack.enter_context(selectors.DefaultSelector())
    for sock in (cmd, data, audio):
        selector.register(sock, selectors.EVENT_READ)
    station = reference_peer(ref, np, cable, audio, result, args.bandwidth,
                             CALLED if native_caller else CALLER)
    payload = random.Random(3492).randbytes(args.payload_bytes)
    (args.output / "source.bin").write_bytes(payload)

    def command(line):
        result.event("native_command", line=line)
        cmd.sendall((line + "\r").encode("ascii"))

    for line in (f"MYCALL {native}", f"BW{args.bandwidth}", "P2P SESSION", "COMPRESSION OFF"):
        command(line)
    if native_caller:
        station.listen()
        command(f"CONNECT {CALLER} {CALLED}")
    else:
        command("LISTEN ON")
        station.originate(CALLED, CALLER)

    sent = closing = False
    native_lines = bytearray()
    native_rx = bytearray()
    last_idle = time.monotonic()
    while time.monotonic() - result.start < args.timeout:
        for key, _ in selector.select(.1):
            if key.fileobj == audio:
                x = np.frombuffer(cable.read_pcm(audio), dtype="<f4").astype(np.float64)
                result.audio("native", x)
                # Feed the native audio bracket with a receive hang time,
                # following the upstream station's live stream / bracket order.
                x = np.pad(x, (0, 12000))
                for off in range(0, len(x), 2048):
                    station.on_rx_stream(x[off:off + 2048])
                station.on_rx_audio(x)
                last_idle = time.monotonic()
            else:
                chunk = key.fileobj.recv(16384)
                if not chunk:
                    raise EOFError("a native host socket closed during the exchange")
                if key.fileobj == data:
                    native_rx.extend(chunk)
                    result.event("native_data", count=len(chunk))
                else:
                    native_lines.extend(chunk)
                    while b"\r" in native_lines:
                        line, _, native_lines = native_lines.partition(b"\r")
                        result.native_line(line.decode("ascii"), args.bandwidth)
        if result.native_connected and result.kestrel_connected and not sent:
            if native_caller:
                data.sendall(payload)
            else:
                station.send(payload)
            result.event("queued", count=len(payload))
            sent = True
        received = result.received if native_caller else native_rx
        if len(received) > len(payload) or received != payload[:len(received)]:
            raise ValueError("destination stream differs from the submitted host bytes")
        drained = (result.native_buffer == 0 if native_caller
                   else station.payload_ledger.confirmed == len(payload))
        if sent and len(received) == len(payload) and drained and not closing:
            (args.output / "received.bin").write_bytes(received)
            levels = result.kestrel_received_levels
            if not native_caller:
                # The real receiver identifies the decoded rows in its diagnostic log.
                log = (args.output / "native.stderr").read_text()
                levels = [int(n) for n in re.findall(r"accepted DATA level (\d+)", log)]
            if max_level not in levels:
                raise ValueError(f"expected level {max_level}; receiver observed {levels}")
            closing = True
            if native_caller:
                command("DISCONNECT")
            else:
                station.disconnect()
        if result.native_disconnected:
            if not closing:
                raise RuntimeError("native peer disconnected before the delivery was acknowledged")
            if station.state in (ref.VaraState.DISCONNECTED, ref.VaraState.LISTENING):
                return {"bandwidth": args.bandwidth, "native_role": args.native_role,
                        "bytes": len(received), "sha256": hashlib.sha256(received).hexdigest(),
                        "levels": levels, "sender_drained": drained, "both_disconnected": True}
        if station.state == ref.VaraState.CONNECTED:
            if not station.service_final_request():
                last_idle = service_station(station, last_idle)
    raise TimeoutError(f"session timed out; received {len(received)}/{len(payload)}, "
                       f"Kestrel state {station.state}, turn {station.turn}")


def main():
    args = parse_args()
    ref = load_reference(args.kestrel_checkout)
    import numpy as np
    helpers = cable_helpers()
    args.output.mkdir(parents=True, exist_ok=False)
    with ExitStack() as stack:
        transcript = stack.enter_context((args.output / "events.jsonl").open("w"))
        result = Evidence(args.output, transcript, args.save_audio)
        try:
            summary = run(args, ref, np, helpers, stack, result)
        except Exception as error:
            result.event("failure", detail=str(error))
            raise
        (args.output / "result.json").write_text(json.dumps(summary, indent=2) + "\n")
        print(json.dumps(summary))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, EOFError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from None
