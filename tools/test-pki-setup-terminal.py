#!/usr/bin/env python3
"""Exercise interactive PKI setup on POSIX. See test-pki-setup-terminal.md."""

import argparse
import io
import json
import os
from pathlib import Path
import runpy
import shlex
import shutil
import tempfile
import time
import traceback

separate = runpy.run_path(str(Path(__file__).with_name("test-pq-separated.py")))
CALLS = separate["CALLS"]
fingerprint = separate["fingerprint"]


def menu(answer):
    return [("Choose an action ", answer)]


def approve(pin, confirm="ENROLL"):
    return [("Issuer-approved SHA-256 ", pin),
            ("Type ENROLL to confirm this is a new station. ", confirm)]


def ports(command="", data=None):
    steps = [("Command port (leave blank to finish) ", command)]
    if data is not None:
        steps.append(("Data port ", data))
    return steps


def snapshot(*dirs):
    return {f: (fingerprint(f.read_bytes()), f.stat().st_mtime_ns)
            for folder in dirs for f in folder.iterdir() if f.is_file()}


def trial(pexpect, cli, binary, root):
    homes = {c: root / ("Test station's home " + c) for c in CALLS}
    for home in homes.values():
        home.mkdir()
    creds = {c: homes[c] / f"Linkwise-{c}-credentials" for c in CALLS}
    profiles = {c: creds[c] / f"{c}.json" for c in CALLS}
    states = {c: homes[c] / f"Linkwise-{c}-state" for c in CALLS}
    private = ["-----BEGIN PRIVATE KEY"]
    checks = 0

    def drive(call, steps, need=(), status=0, configured=None):
        nonlocal checks
        env = dict(os.environ, HOME=str(homes[call]), TERM="xterm-256color")
        env.pop("LINKWISE_PQ_STATE", None)
        if configured is not None:
            env["LINKWISE_PQ_STATE"] = str(configured)
        output = io.StringIO()
        proc = pexpect.spawn(str(cli), ["pki", "setup"], cwd=str(homes[call]), env=env,
                             encoding="utf-8", dimensions=(40, 130), timeout=20)
        try:
            proc.logfile_read = output
            assert os.isatty(proc.child_fd)
            deadline = time.monotonic() + 20
            for prompt, answer in steps:
                proc.expect_exact(prompt, timeout=max(0, deadline - time.monotonic()))
                if answer is None:
                    proc.sendeof()
                else:
                    proc.sendline(str(answer))
            proc.expect(pexpect.EOF, timeout=max(0, deadline - time.monotonic()))
        finally:
            proc.close(force=True)
        text = output.getvalue().replace("\r\n", "\n")
        assert all(secret not in text for secret in private)
        assert proc.exitstatus == status
        assert "Strict chat is available" in text
        assert "Ordinary chat stays unencrypted by default." in text
        assert all(part in text for part in need)
        checks += 1
        return text

    def identify(call, action):
        return menu(action) + [
            ("Your station callsign ", call.lower()),
            (f"Private credential directory [{creds[call]}] ", ""),
        ]

    def select(call, answer=""):
        return [(f"Separate private trust directory [{states[call]}] ", answer)]

    def inspect(call, answer=""):
        return (menu("4") + [("Path to your private strict JSON profile ", profiles[call])]
                + select(call, answer))

    call = CALLS[0]
    for choice in ("", "q", "Q"):
        drive(call, menu(choice))
    drive(call, menu("7"), ["choose 1, 2, 3, 4 or Q"], status=2)
    drive(call, menu(None), ["input closed"], status=1)
    drive(call, menu("1"), ["TLS 1.3 with P-256 + ML-KEM-768, ML-DSA-65",
                            "Signed text and receipts verified both ways."])
    assert all(not list(home.iterdir()) for home in homes.values())
    print("PASS menu defaults, quit, EOF, invalid action and local demo", flush=True)

    def request(call, station):
        steps = identify(call, "2")
        prompt = "Type REQUEST to create or resume the key and public request. "
        drive(call, steps + [(prompt, "")])
        assert not creds[call].exists()
        text = drive(call, steps + [(prompt, "REQUEST")],
                     ["Waiting for issuer. Share only", "Return to option 3"])
        csr = creds[call] / f"{call}.csr"
        key = creds[call] / f"{call}.key"
        pin = fingerprint(csr.read_bytes())
        private.append(key.read_text(encoding="ascii").splitlines()[1])
        assert private[-1] not in text and pin in text
        saved = fingerprint(key.read_bytes())
        drive(call, steps + [(prompt, "REQUEST")], [pin, "Waiting for issuer."])
        assert fingerprint(key.read_bytes()) == saved and fingerprint(csr.read_bytes()) == pin
        # The shared issuer harness expects a fixed layout during issuance.
        creds[call].rename(station)

    public = separate["issue"](root, binary, request)
    for call in CALLS:
        (root / call).rename(creds[call])
    manifests, _, _ = separate["public_approvals"](binary, public)
    pins = {c: fingerprint(manifests[c]) for c in CALLS}
    print("PASS default paths, canceled and repeated requests, independent public approvals",
          flush=True)

    for call, peer in (CALLS, CALLS[::-1]):
        profile, state = profiles[call], states[call]
        steps = identify(call, "3") + [
            ("Directory containing the issuer’s public files ", public),
            ("Approved peer callsigns separated by spaces ", peer.lower()),
        ]
        prompt = "Type IMPORT to proceed. "
        drive(call, steps + [(prompt, "cancel")])
        assert not profile.exists()
        receive = steps + [(prompt, "IMPORT")] + select(call)
        need = [f"Validated strict profile for {call}. Peers: {peer}",
                manifests[call].decode("ascii"), "First installation only."]
        if call == CALLS[0]:
            drive(call, receive + [("Issuer-approved SHA-256 ", "")], need)
            assert profile.exists() and not state.exists()
            drive(call, inspect(call) + approve(pins[call], ""), need)
            drive(call, inspect(call) + approve(pins[peer]), ["fingerprint mismatch"], status=1)
            drive(call, inspect(call) + approve(pins[call][:-1]), ["64-hex-digit"], status=2)
            drive(call, inspect(call) + approve(pins[call]), ["LINKWISE_PQ_STATE"],
                  status=1, configured=states[peer])
            assert not state.exists()
            receive = inspect(call)
        command, data = (7001, 7002) if call == CALLS[0] else (7101, 7102)
        text = drive(call, receive + approve(pins[call]) + ports(command, data),
                     need + ["Enrolled. The profile check passed.", "No call will start.",
                             "verified, encrypted"])
        # Parse only. Never execute a generated command or connect to a port.
        sample, = [line for line in text.splitlines() if line.startswith("LINKWISE_PQ_STATE=")]
        assert shlex.split(sample) == [f"LINKWISE_PQ_STATE={state}", "linkwise", "chat",
                                       "--pki", str(profile), "--encrypt", call,
                                       str(command), str(data)]
        with separate["environment"](profile, states):
            separate["bench"]["pki"](cli, "check", profile)
        print(f"PASS {call} guided approval, enrollment, quoted launch example and check", flush=True)

        record = state / f"{call}.json"
        marker = creds[call] / f".{call}.enrolled"
        before = snapshot(state, creds[call])
        already = ["already enrolled. Inspection did not modify its state."]
        drive(call, inspect(call) + ports(), already)
        drive(call, identify(call, "2") + select(call) + ports(1, 65535), already + ["1 65535"])
        drive(call, inspect(call) + ports(0), ["port from 1 to 65535"], status=2)
        drive(call, inspect(call) + ports(21, 65536), ["port from 1 to 65535"], status=2)
        drive(call, inspect(call) + ports(21, 21), ["ports must differ"], status=2)
        wrong = homes[call] / "wrong"
        drive(call, inspect(call, wrong), ["recover the verified current store"], status=1)
        assert not wrong.exists()
        held = record.rename(state / "held")
        drive(call, inspect(call), ["recover the verified current store"], status=1)
        assert not record.exists()
        held.rename(record)
        old = marker.rename(creds[call] / "marker-held")
        drive(call, inspect(call) + ports(), already)
        assert not marker.exists()
        old.rename(marker)
        assert snapshot(state, creds[call]) == before
        saved = profile.rename(creds[call] / "held-profile")
        config = json.loads(saved.read_bytes())
        config["trust_generation"] = 2
        profile.write_text(json.dumps(config), encoding="utf-8")
        drive(call, inspect(call), ["different enrolled identity or generation"], status=1)
        profile.unlink()
        saved.rename(profile)
        assert snapshot(state, creds[call]) == before
        print(f"PASS {call} read-only inspection, prior and missing state, generation and ports",
              flush=True)
    assert checks == 39
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", required=True, help="Linkwise executable with native setup")
    parser.add_argument("--openssl", required=True, help="OpenSSL 3.5+ executable")
    args = parser.parse_args()
    if os.name != "posix" or not __debug__:
        parser.error("use POSIX Python with assertions enabled")
    try:
        import pexpect
    except ImportError:
        parser.error("install Pexpect 4 in a development environment")

    def executable(name):
        path = shutil.which(name)
        if not path:
            parser.error("supply executable paths for --cli and --openssl")
        return Path(path).absolute()

    cli, binary = executable(args.cli), executable(args.openssl)
    os.umask(0o077)
    try:
        digest = fingerprint(cli.read_bytes())
        with tempfile.TemporaryDirectory(prefix="lw-setup-terminal-") as scratch:
            checks = trial(pexpect, cli, binary, Path(scratch).resolve())
            assert digest == fingerprint(cli.read_bytes())
    except Exception as exc:
        # Pexpect exceptions can include prompts, answers and captured key data.
        lines = [str(frame.lineno) for frame in traceback.extract_tb(exc.__traceback__)
                 if frame.filename == __file__]
        raise SystemExit(f"FAIL {type(exc).__name__} at script lines {', '.join(lines)}. "
                         "Terminal output withheld.") from None
    print(f"PASS {checks} real PTY sessions, CLI SHA-256 {digest}", flush=True)


if __name__ == "__main__":
    main()
