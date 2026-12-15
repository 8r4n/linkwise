#!/usr/bin/env python3
"""Exercise strict Linkwise chat against an independent OpenSSL 3.5 test peer."""

import argparse
import base64
from contextlib import ExitStack
import json
import os
from pathlib import Path
import runpy
import socket
import subprocess
import tempfile

bench = runpy.run_path(str(Path(__file__).with_name("test-pq-chat.py")))
Chat = runpy.run_path(str(Path(__file__).with_name("test-varac-chat.py")))["Chat"]
LOCAL, PEER = bench["CALLS"]
SUITE = b"linkwise-chat/3\0TLS13-P256MLKEM768-AES256GCM-SHA384-MLDSA65\0"


def exact(sock, length):
    data = bytearray()
    while len(data) < length:
        part = sock.recv(length - len(data))
        if not part:
            raise RuntimeError("OpenSSL peer stopped before the expected record")
        data.extend(part)
    return bytes(data)


def statement(sock, args, folder, sid, local_caller, text, commitment):
    prefix = exact(sock, 5)
    assert prefix[:4].isdigit() and prefix[4:] == b" "
    n = int(prefix[:4])
    assert 3358 <= n <= 4382
    evidence = dict(session=base64.b64encode(sid), sender_is_caller=local_caller,
                    record=base64.b64encode(exact(sock, n)))
    return bench["check_statement"](args.openssl, folder / (PEER + ".json"),
                                    evidence, LOCAL, text, commitment)


def reply(args, folder, pins, sid, peer_caller, text, commitment):
    body = b"M" + (1).to_bytes(8, "big") * 2 + commitment + text.encode()
    payload = SUITE + sid + bytes([peer_caller]) + pins[PEER] + pins[LOCAL] + body
    fields = (b"linkwise/chat/message/3", PEER.encode(), LOCAL.encode(), payload)
    signed = b"LINKWISE-PKI\0" + b"".join(len(x).to_bytes(8, "big") + x for x in fields)
    (folder / "reply.input").write_bytes(signed)
    signature = bench["openssl"](args.openssl, folder, "pkeyutl", "-sign", "-rawin",
                                 "-inkey", PEER + ".key", "-in", "reply.input")
    assert len(signature) == 3309
    record = body + signature
    return str(len(record)).encode() + b" " + record


def station_socket(stack, ports, index):
    return stack.enter_context(socket.create_connection(("127.0.0.1", ports[index]), timeout=10))


def exchange(args, folder, local_caller, case):
    calls = (LOCAL, PEER) if local_caller else (PEER, LOCAL)
    profile = folder / (LOCAL + ".json")
    pins = {}
    for call in calls:
        config = json.loads((folder / (call + ".json")).read_bytes())
        pins[call] = bytes.fromhex(config["signing"]["sha256"])
    context = SUITE + b"".join(bytes([len(c)]) + c.encode() + pins[c] for c in calls)
    (folder / "context.bin").write_bytes(context)
    line, response = "Linkwise to OpenSSL sample 591", "OpenSSL reply sample 265"
    with ExitStack() as sockets, ExitStack() as stack:
        relay = bench["Loopback"](stack, calls, False)
        cmd = station_socket(sockets, relay.ports[calls.index(PEER)], 0)
        data = station_socket(sockets, relay.ports[calls.index(PEER)], 1)
        data.settimeout(None)
        chat = Chat(stack, args.cli, LOCAL, relay.ports[calls.index(LOCAL)], ["--pki", profile])
        if local_caller:
            chat.enter(f"/connect {PEER}")
        else:
            chat.enter("/listen on")
            chat.expect("Listening enabled", seconds=10)
            cmd.sendall(f"CONNECT {PEER} {LOCAL}\r".encode())
            assert exact(cmd, 3) == b"OK\r"
        notice = f"CONNECTED {calls[0]} {calls[1]} 500\r".encode()
        assert exact(cmd, len(notice)) == notice

        listening = "off" if local_caller else "on"
        if case == "binding":
            # The caller can still be waiting for the modem to accept its
            # first handshake flight. Exercise the verification guard only
            # once the queue is clear. The peer has not started TLS yet.
            chat.expect(f"listen {listening} | verifying peer", seconds=10)
            chat.enter(line)
            chat.expect("wait for peer verification", seconds=10)

        control, child = socket.socketpair()
        stack.enter_context(control)
        stack.enter_context(child)
        control.settimeout(20)
        role = "responder" if local_caller else "caller"
        proc = stack.enter_context(subprocess.Popen(
            [args.peer, role, str(child.fileno()), case], cwd=folder,
            pass_fds=(child.fileno(),), stdin=data, stdout=data,
            env=dict(os.environ, OPENSSL_CONF=os.devnull)))
        stack.callback(proc.kill)
        child.close()
        sid = None
        if case != "binding":
            sid = exact(control, 32)
            chat.expect(f"Verified peer: {PEER}", seconds=10)
            chat.expect(bench["NOTICE"], seconds=10)
            chat.expect(f"listen {listening} | verified, encrypted", seconds=10)
            chat.enter(line)
            chat.expect("Modem acknowledged queued text #1", seconds=10)
            first = statement(control, args, folder, sid, local_caller, line, bytes(32))
            signer_role = local_caller if case == "role" else not local_caller
            credit = bytes([first[0] ^ 1]) + first[1:] if case == "ack" else first
            control.sendall(reply(args, folder, pins, sid, signer_role, response, credit))
            control.shutdown(socket.SHUT_WR)

        if case == "positive":
            chat.expect(f"<{PEER:9} |E> {response}", seconds=10)
            chat.expect("Peer received through #1", seconds=10)
            session, digest = bench["proof"](args.cli, args.openssl, chat, profile,
                                              PEER, calls[0], response, first)
            assert base64.b64decode(session) == sid
            chat.enter("/ack")
            chat.expect("Receipt queued", seconds=10)
            statement(control, args, folder, sid, local_caller, None, digest)
            chat.enter("/disconnect")
            chat.expect(f"{PEER} left the chat", seconds=10)
        else:
            expected = {
                "binding": "TLS binding does not match",
                "role": "strict chat signature verification",
                "ack": "signed receipt does not match",
            }[case]
            # Check all output since our last positive event, before consuming any
            # redrawn rows. A refused reply must neither display nor grant credit.
            finish = b"Disconnected" if case == "binding" else b"Delivery unconfirmed"
            def refused():
                latest = chat.output[chat.output.rfind(b"\x1b[2J"):]
                return (finish in chat.output and expected.encode() in chat.output
                        and (case != "binding" or line.encode() in latest))

            with chat.changed:
                assert chat.changed.wait_for(refused, 10), chat.output[-1800:]
                assert response.encode() not in chat.output
                assert b"Peer received through" not in chat.output
                if case == "binding":
                    assert b"Verified peer" not in chat.output
                    assert b"Encryption enabled" not in chat.output
                    os.write(chat.pty, b"\x15")
            if case != "binding":
                for kind in ("proof", "receipt-proof"):
                    rejected = folder / "forbidden.proof"
                    chat.enter(f"/{kind} {rejected}")
                    chat.expect("Proof export failed", seconds=10)
                    assert not rejected.exists()
        assert proc.wait(timeout=8) == 0
        notices = bytearray()
        while b"DISCONNECTED\r" not in notices:
            notices.extend(exact(cmd, 1))
            assert len(notices) < 16384
        chat.quit()
    for stream in relay.wire:
        bench["check_wire"](stream, (line, response))
    label = "full mutual strict TLS, exporters, text, reply and receipt" if case == "positive" \
        else f"refused wrong {case}"
    print(f"PASS OpenSSL {role}, {label}, DATA bytes "
          f"{len(relay.wire[0])}/{len(relay.wire[1])}", flush=True)
    return sid


def main():
    if not __debug__:
        raise RuntimeError("run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("cli", "openssl", "peer"):
        parser.add_argument("--" + name, type=lambda p: Path(p).resolve(strict=True), required=True)
    args = parser.parse_args()
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as root:
        folder = Path(root).resolve() / "fixture"
        bench["issue"](folder, args.openssl)
        bench["enroll"](args.cli, folder)
        sessions = set()
        for case in ("positive", "binding", "role", "ack"):
            for local_caller in (True, False):
                sid = exchange(args, folder, local_caller, case)
                if sid is not None:
                    assert sid not in sessions
                    sessions.add(sid)


if __name__ == "__main__":
    main()
