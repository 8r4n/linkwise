#!/usr/bin/env python3
"""Check the managed native modem admission and terminal receipt.

Prerequisites: Python 3.9+, a local linkwise-modemd built with audio-device,
and a station configuration accepted by --check-config. In normal mode the
named input must produce samples. The script sends VERSION, then cancels via
the private supervisor pipe. It sends no CONNECT or modem waveform command.

Use --expect-audio-error without a station argument for a radio-free check.
It creates a BW2300 configuration with unique nonexistent audio endpoints,
rejects a competing journal for the same devices, authenticates both sockets,
and checks that the input error produces an inactive,
balanced receipt. The receipt journal and fake configuration live in a temporary
directory removed on exit. stdout contains the verified receipt and mode.

Normal usage:
    python3 tools/test-managed-station.py MODEMD station.json
Radio-free setup/cleanup checks:
    python3 tools/test-managed-station.py MODEMD --expect-audio-error
    python3 tools/test-managed-station.py MODEMD --cancel-before-attach

The cancellation mode closes the supervisor pipe after readiness and verifies
terminal cleanup before any host sockets or audio devices are opened.

This checks the private client protocol and cleanup. It cannot qualify audio
presentation, physical PTT release, RF output or reference-peer interoperability.
"""
import argparse
import json
from pathlib import Path
import queue
import secrets
import socket
import subprocess
import tempfile
import threading
import uuid


def collect_lines(stream, lines):
    for line in stream:
        lines.put(line)
    lines.put(None)


def next_record(lines, timeout):
    line = lines.get(timeout=timeout)
    if line is None:
        raise RuntimeError("modem ended before the expected JSON record")
    return json.loads(line)


def version(stream):
    stream.sendall(b"VERSION\r")
    reply = bytearray()
    while len(reply) < 1024:
        byte = stream.recv(1)
        if not byte:
            raise RuntimeError("command socket closed before VERSION reply")
        if byte == b"\r":
            if reply.startswith(b"VERSION "):
                return
            reply.clear()  # A bounded unsolicited status can precede the reply.
        else:
            reply.extend(byte)
    raise RuntimeError("VERSION reply exceeded the command limit")


def run(args, root):
    owner, epoch = str(uuid.uuid4()), str(uuid.uuid4())
    secret = secrets.token_hex(32)
    station = args.station
    missing_input = "Linkwise qualification absent input " + str(uuid.uuid4())
    if args.expect_audio_error or args.cancel_before_attach:
        station = root / "station.json"
        station.write_text(json.dumps({
            "version": 1, "callsign": "N0CALL", "bandwidth": 2300,
            "input": {"name": missing_input, "channel": 0},
            "output": {"name": "Linkwise qualification absent output " + str(uuid.uuid4()), "channel": 0},
        }), encoding="utf-8")
    elif station is None:
        raise ValueError("provide station.json or select a radio-free mode")
    request = {
        "owner": owner, "epoch": epoch, "capability": secret,
        "journal": str(root / "session.json"), "max_duration_ms": 15000,
    }
    lines = queue.Queue()
    sockets = []
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(
            [str(args.modem.resolve()), "--serve-managed-station", str(station.resolve())],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
        )
        threading.Thread(target=collect_lines, args=(process.stdout, lines), daemon=True).start()
        try:
            process.stdin.write((json.dumps(request) + "\n").encode())
            process.stdin.flush()
            ready = next_record(lines, 10)
            if ready.get("owner") != owner or ready.get("epoch") != epoch:
                raise RuntimeError("readiness identity differs from admission")
            if ready.get("physical_release_qualified") is not False:
                raise RuntimeError("unexpected physical release qualification")
            competing = dict(request)
            competing.update(owner=str(uuid.uuid4()), epoch=str(uuid.uuid4()),
                             capability=secrets.token_hex(32), journal=str(root / "competing.json"))
            blocked = subprocess.run(
                [str(args.modem.resolve()), "--serve-managed-station", str(station.resolve())],
                input=(json.dumps(competing) + "\n").encode(), capture_output=True, timeout=10,
            )
            if blocked.returncode == 0 or blocked.stdout or b"native audio device is already owned" not in blocked.stderr:
                raise RuntimeError("a competing journal did not respect native device ownership")
            if not args.cancel_before_attach:
                for field in ["control_port", "data_port"]:
                    stream = socket.create_connection(("127.0.0.1", ready[field]), timeout=10)
                    sockets.append(stream)
                    stream.sendall((secret + "\n").encode())
            if not args.expect_audio_error:
                if not args.cancel_before_attach:
                    version(sockets[0])
                process.stdin.close()
                process.stdin = None
            result = process.wait(timeout=20)
            final = next_record(lines, 5)["session_receipt"]
            if final["identity"] != {"owner": owner, "epoch": epoch} or final["active"]:
                raise RuntimeError("terminal receipt does not retire the admitted identity")
            counts = final["bytes"]
            if counts["accepted"] != sum(counts[field] for field in [
                "queued", "acknowledged", "discarded", "unresolved"
            ]) or any(counts.values()):
                raise RuntimeError("VERSION-only trial has an unexpected byte receipt")
            errors.seek(0)
            diagnostic = errors.read().decode(errors="replace")
            if args.expect_audio_error:
                if result == 0 or missing_input not in diagnostic:
                    raise RuntimeError("expected the named input device error")
            elif result != 0:
                raise RuntimeError("managed station failed: " + diagnostic)
            mode = "version"
            if args.expect_audio_error:
                mode = "missing-input"
            elif args.cancel_before_attach:
                mode = "cancel-before-attach"
            return {"mode": mode, "receipt": final}
        finally:
            for stream in sockets:
                stream.close()
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
            if process.stdin is not None:
                process.stdin.close()
            process.stdout.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("modem", type=Path)
    parser.add_argument("station", type=Path, nargs="?")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--expect-audio-error", action="store_true")
    mode.add_argument("--cancel-before-attach", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="linkwise-native-admission-") as temporary:
        print(json.dumps(run(args, Path(temporary))))


if __name__ == "__main__":
    main()
