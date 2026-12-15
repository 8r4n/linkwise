#!/usr/bin/env python3
"""Exercise native chat with and without a provider. See test-pq-no-provider.md."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import pty
import runpy
import select
import shutil
import socket
import subprocess
import tempfile
from unittest.mock import patch

bench = runpy.run_path(str(Path(__file__).with_name("test-pq-chat.py")))
CALLS = bench["CALLS"]
PROBE = "Keep this strict draft private 9081"


def startup(cli, folder):
    """Detect a connection even if the client exits before sending any DATA."""
    unavailable = b"this build does not support PKI or encrypted file transfer"
    with ExitStack() as stack:
        master, slave = pty.openpty()
        stack.callback(os.close, master)
        stack.callback(os.close, slave)
        listeners = [stack.enter_context(socket.socket()) for _ in range(2)]
        for sock in listeners:
            sock.bind(("127.0.0.1", 0))
            sock.listen(2)
        ports = [str(sock.getsockname()[1]) for sock in listeners]
        for call in CALLS:
            profile = folder / (call + ".json")
            result = subprocess.run([cli, "pki", "check", profile], capture_output=True, timeout=10)
            assert result.returncode == 2 and not result.stdout, result
            assert b"PKI support is unavailable in this build" in result.stderr
            for options, code, diagnostic in (
                (["--pki", profile], 2, unavailable),
                (["--pki", profile, "--encrypt"], 2, unavailable),
                (["--encrypt"], 2, b"--encrypt requires --pki FILE"),
                ([], 1, b"LINKWISE_PQ_STATE requires strict native chat"),
            ):
                result = subprocess.run([cli, "chat", *options, call, *ports], stdin=slave,
                                        stdout=slave, stderr=subprocess.PIPE,
                                        start_new_session=True, timeout=10)
                assert result.returncode == code and diagnostic in result.stderr, result
                assert not select.select(listeners, [], [], 0)[0], "unexpected host attachment"
    print("PASS both station profiles, encryption requests and strict launcher refused "
          "before command or DATA attachment", flush=True)


class HeldHello(bench["Loopback"]):
    """Hold the caller's first bytes until the strict user has submitted a draft."""

    def interrupt_line(self, endpoints, destination, data):
        assert self.inject.wait(20), "timed out waiting for draft"
        self.cut = None
        destination.sendall(data)
        return False  # Record and acknowledge the original bytes at the source.


def client_hello_only(sent):
    """One LW3 frame can carry a ClientHello split over several TLS records."""
    bench["check_wire"](sent, [PROBE])
    size, _, frame = sent.partition(b" ")
    assert len(frame) == int(size)
    data = frame[4:]
    handshake = bytearray()
    while data:
        assert len(data) >= 5 and data[0] == 22, "unexpected TLS content type"
        end = 5 + int.from_bytes(data[3:5], "big")
        assert 5 < end <= len(data)
        handshake.extend(data[5:end])
        data = data[end:]
    assert len(handshake) > 4 and handshake[0] == 1
    assert len(handshake) == 4 + int.from_bytes(handshake[1:4], "big")


def incompatible(cli, strict_cli, folder, strict_index):
    Chat = bench["terminal_driver"]()
    with ExitStack() as stack:
        relay = HeldHello(stack, CALLS, False)
        relay.cut = 0  # Enable the loopback's caller DATA interception hook.
        strict = CALLS[strict_index]
        protected = Chat(stack, strict_cli, strict, relay.ports[strict_index],
                         ["--pki", str(folder / (strict + ".json"))])
        with patch.dict(os.environ):
            os.environ.pop("LINKWISE_PQ_STATE")
            plain = Chat(stack, cli, CALLS[1 - strict_index], relay.ports[1 - strict_index])
        caller, listener = (plain, protected) if strict_index else (protected, plain)
        listener.enter("/listen on")
        listener.expect("Listening enabled", seconds=10)
        caller.enter(f"/connect {CALLS[1]}")
        try:
            caller.rows("Connected at BW500", " | TX pending")
            listener.rows("Connected at BW500")
            protected.enter(PROBE)
            protected.rows("wait for peer verification" if strict_index else "Text kept as draft",
                           PROBE)
        finally:
            relay.inject.set()
        listener.rows("Verification failed" if strict_index else "Chat v2 rejected")
        for station in (caller, listener):
            station.rows("Disconnected", " | idle | ")
            with station.changed:
                for notice in (b"Chat v2 ready", b"Verified peer:", b"Encryption enabled",
                               b"Peer received through"):
                    assert notice not in station.output, notice
        protected.rows("Disconnected", PROBE)
        assert PROBE.encode() not in plain.output
        os.write(protected.pty, b"\x15")  # Clear the retained draft with Ctrl-U.
        caller.quit()
        listener.quit()
    sent, reply = relay.wire
    assert not reply and PROBE.encode() not in sent
    if strict_index:
        assert len(sent) == 17 and sent.startswith(b"14 \x00LW2H\x01"), "expected only v2 hello"
    else:
        client_hello_only(sent)
    print(f"PASS strict {strict} refused mixed session, draft retained, "
          f"caller/responder DATA {len(sent)}/0 bytes", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True, help="default build without PKI")
    parser.add_argument("--strict-cli", type=Path, required=True, help="strict provider build")
    parser.add_argument("--openssl", default="openssl", help="OpenSSL 3.5+ executable")
    args = parser.parse_args()
    binary = shutil.which(args.openssl)
    if not __debug__ or not binary:
        parser.error("enable Python assertions and provide OpenSSL 3.5+")
    binary = Path(binary).absolute()
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="lw-no-provider-") as root:
        os.environ["HOME"] = root
        os.environ.pop("LINKWISE_PQ_STATE", None)
        for executable, strict in ((args.cli, False), (args.strict_cli, True)):
            caps = json.loads(bench["pki"](executable, "capabilities"))
            assert caps["encryption_default"] is False
            assert caps["experimental_pq_chat"] is strict
            assert caps["strict_profile_requires_encryption"] is strict
        bench["plain_default"](args.cli)
        folder = Path(root).resolve() / "bench"
        bench["issue"](folder, binary)
        bench["enroll"](args.strict_cli, folder)
        bench["chat"](args.strict_cli, binary, folder, CALLS)
        startup(args.cli, folder)
        for index in (0, 1):
            incompatible(args.cli, args.strict_cli, folder, index)


if __name__ == "__main__":
    main()
