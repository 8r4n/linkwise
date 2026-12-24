"""Prepare an attended fragment or verify received fragments. Never opens a radio."""

import argparse
import json
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile

from fragments import LAYOUTS, PREFIX, SIGNATURE_BYTES, check_record, digest, reference


def verify(record, expected, key, pin, openssl):
    check_record(record, expected)
    if digest(key) != pin:
        raise ValueError("wrong public key pin")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pem, text, sig = (root / name for name in ("public.pem", "text", "signature"))
        pem.write_bytes(key)
        text.write_bytes(record[2:12])
        sig.write_bytes(record[12:])

        def run(*args):
            return subprocess.run([str(openssl), *args], capture_output=True,
                                  env={"OPENSSL_CONF": "/dev/null"}, timeout=15, check=True)

        der = run("pkey", "-pubin", "-in", pem, "-outform", "DER").stdout
        # ML-DSA-65 SubjectPublicKeyInfo with absent parameters and a 1952-byte key.
        if len(der) != 1974 or not der.startswith(bytes.fromhex("308207b2300b0609608648016503040312038207a100")):
            raise ValueError("expected ML-DSA-65 public key")
        run("pkeyutl", "-verify", "-rawin", "-pubin", "-inkey", pem,
            "-in", text, "-sigfile", sig)


def stage(template, record, expected, mode, index, modem):
    import station

    station.validate(template)
    if template.get("start") != station.ON_DEMAND or "fragment_index" in template:
        raise ValueError("use a fresh operator-start template")
    layout = LAYOUTS[mode]
    packet = layout.packet(record, expected, index)
    wav = reference(modem, layout, packet)
    profile = dict(template, transfer_sha256=expected, fragment_mode=mode, fragment_index=index,
                   frame_id="H" + secrets.token_hex(4).upper(), approval=secrets.token_hex(16),
                   sha256=digest(wav))
    profile.pop("payload_text", None)
    station.validate(profile)
    return profile, wav


def frames(paths):
    for path in paths:
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                if not line.strip():
                    continue
                item = json.loads(line)
                if isinstance(item, list):
                    yield from item
                else:
                    yield from item["bw500_data_frames"]


def transfer(args):
    layout = LAYOUTS[args.mode]
    key = args.key.read_bytes()
    if args.command == "recover":
        if not re.fullmatch("[0-9a-f]{64}", args.record_sha256):
            raise ValueError("expected signed record SHA-256")
        if args.mode == "detached":
            if not args.signature or not re.fullmatch("[0-9a-f]{4}", args.tag or ""):
                raise ValueError("detached mode needs signature file and four-digit hex tag")
            tag = bytes.fromhex(args.tag)
        else:
            if args.signature or args.tag:
                raise ValueError("full mode only accepts in-band signature")
            tag = bytes.fromhex(args.record_sha256[:4])
        body, info = layout.recover(frames(args.logs), tag)
        if body is None:
            print(json.dumps(dict(info, verified=False)))
            return 2
        record = body if args.mode == "full" else PREFIX + body + args.signature.read_bytes()
        verify(record, args.record_sha256, key, args.key_sha256, args.openssl)
        print(json.dumps(dict(info, verified=True, message=record[2:12].decode("ascii"))))
        return 0

    record = PREFIX + args.message.read_bytes() + args.signature.read_bytes()
    if len(record) != 12 + SIGNATURE_BYTES or args.message.stat().st_size != 10:
        raise ValueError("expected 10 bytes of text and 3309 bytes of signature")
    expected = digest(record)
    verify(record, expected, key, args.key_sha256, args.openssl)
    if args.command == "plan":
        tag = layout.packet(record, expected, 0)[:2].hex()
        print(json.dumps(dict(mode=args.mode, record_sha256=expected, tag=tag,
                              data=list(range(layout.count)), repair=list(range(layout.count, layout.total)))))
        return 0

    if args.record_sha256 != expected:
        raise ValueError("transfer changed since plan")
    template = json.loads(args.template.read_text())
    profile, wav = stage(template, record, expected, args.mode, args.index, args.modem)
    args.out.mkdir(mode=0o700)
    (args.out / "attended-record.bin").write_bytes(record)
    (args.out / "attended.wav").write_bytes(wav)
    (args.out / "attended.json").write_text(json.dumps(profile) + "\n")
    print(json.dumps(dict(staged=args.index, mode=args.mode, frame_id=profile["frame_id"])))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "stage", "recover"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--mode", choices=LAYOUTS, required=True)
        cmd.add_argument("--openssl", type=Path, required=True)
        cmd.add_argument("--key", type=Path, required=True)
        cmd.add_argument("--key-sha256", required=True)
        cmd.add_argument("--signature", type=Path, required=name != "recover")
        if name != "plan":
            cmd.add_argument("--record-sha256", required=True)
        if name == "recover":
            cmd.add_argument("--tag")
            cmd.add_argument("logs", type=Path, nargs="+")
        else:
            cmd.add_argument("--message", type=Path, required=True)
        if name == "stage":
            cmd.add_argument("--template", type=Path, required=True)
            cmd.add_argument("--modem", type=Path, required=True)
            cmd.add_argument("--index", type=int, required=True)
            cmd.add_argument("--out", type=Path, required=True)
    try:
        return transfer(parser.parse_args())
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        print("Transfer rejected", str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
