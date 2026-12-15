#!/usr/bin/env python3
"""Strict chat refusal tests on two local PTYs. See test-pq-refusal.md."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import runpy
import shutil
import tempfile

bench = runpy.run_path(str(Path(__file__).with_name("test-pq-chat.py")))
Chat = runpy.run_path(str(Path(__file__).with_name("test-varac-chat.py")))["Chat"]
CALLS = bench["CALLS"]
TAG = b"\0LW3"
DRAFT = "Dahlia withheld draft 6109"
OLD = "Previously verified amber 6190"
NEW = "Never deliver indigo 9218"
FRESH = "New call only violet 9922"
REFUSALS = ("alpn", "version", "group", "cipher", "tag", "overflow", "cut-hello")


def frame(data):
    assert 0 < len(data) <= 2304
    return f"{len(data) + 4} ".encode() + TAG + data


def wrong_offer(data, case):
    """Change one ClientHello choice while retaining lengths and record splits."""
    def size(buf, offset):
        return int.from_bytes(buf[offset:offset + 2], "big")

    pieces = []
    body = bytearray()
    while data:
        n = 5 + size(data, 3)
        assert data[0] == 22 and 5 < n <= len(data), "expected handshake records"
        pieces.append((data[:5], len(body), len(body) + n - 5))
        body.extend(data[5:n])
        data = data[n:]
    assert body[0] == 1 and int.from_bytes(body[1:4], "big") == len(body) - 4
    # Handshake header, legacy version, random, session ID and suite vector.
    pos = 38
    pos += 1 + body[pos]
    suites = pos + 2
    pos = suites + size(body, pos)
    assert body[suites:pos] in (b"\x13\x02", b"\x13\x02\x00\xff")
    pos += 1 + body[pos]  # legacy compression methods
    assert pos + 2 + size(body, pos) == len(body)
    pos += 2
    extensions = {}
    while pos < len(body):
        kind, length = size(body, pos), size(body, pos + 2)
        assert kind not in extensions and pos + 4 + length <= len(body)
        extensions[kind] = memoryview(body)[pos + 4:pos + 4 + length]
        pos += 4 + length
    if case == "alpn":
        assert bytes(extensions[16]).endswith(b"linkwise-chat/3")
        extensions[16][-1] = ord("2")
    elif case == "version":
        assert bytes(extensions[43]) == b"\x02\x03\x04"
        extensions[43][-1] = 3
    elif case == "group":
        groups, shares = extensions[10], extensions[51]
        assert len(groups) == 4 and groups[2:] == shares[2:4]
        assert len(shares) == size(shares, 4) + 6
        groups[2:] = shares[2:4] = b"\xfa\xfa"
    else:
        assert case == "cipher"
        body[suites + 1] = 1
    return b"".join(header + body[start:end] for header, start, end in pieces)


class Relay(bench["Loopback"]):
    """Use the test host's interception hook on caller DATA only."""

    def __init__(self, stack, calls, case, replay):
        super().__init__(stack, calls, False)
        self.case = case
        self.replay = replay
        self.pending = bytearray()
        self.original = []
        self.injected = bytearray()
        if case in REFUSALS:
            self.cut = 0  # Hold ClientHello until the responder tries a draft.

    def interrupt_line(self, endpoints, destination, data):
        self.pending.extend(data)
        while b" " in self.pending:
            digits, _, rest = self.pending.partition(b" ")
            n = int(digits)
            assert 4 < n <= 2308
            if len(rest) < n:
                break
            assert rest.startswith(TAG)
            self.pending = rest[n:]
            payload = bytes(rest[4:n])
            self.original.append(payload)
            changed = self.transform(payload)
            if changed:
                self.injected.extend(changed)
                destination.sendall(changed)
            if self.case in ("cut-hello", "cut-data") and self.connected:
                self.connected = False
                for index in (1, 0):
                    endpoints[index, "command"].sendall(b"DISCONNECTED\r")
        return False  # Retain and acknowledge the original bytes at the source.

    def transform(self, payload):
        if self.case == "fragmented":
            # Force LW3 boundaries inside a TLS header and encrypted body.
            return b"".join(frame(payload[a:b]) for a, b in
                            [(0, 1), (1, 4), (4, 5), (5, 17), (17, None)])
        if len(self.original) > 1:
            return b""
        if self.case in REFUSALS:
            assert self.inject.wait(15), "no retained draft"
        if self.case == "tag":
            return frame(payload).replace(TAG, b"\0LW2", 1)
        if self.case == "overflow":
            return b"2309 " + TAG + bytes(2305)
        if self.case in ("cut-hello", "cut-data"):
            return frame(payload[:4])
        if self.case == "corrupt":
            assert payload[0] == 23
            return frame(payload[:5] + bytes([payload[5] ^ 1]) + payload[6:])
        if self.case == "replay":
            assert self.replay and self.replay[0] != payload
            return b"".join(frame(old) for old in self.replay)
        return frame(wrong_offer(payload, self.case))


def wait(station, *messages):
    """Wait without consuming terminal output needed for negative assertions."""
    with station.changed:
        def visible():
            return all(text.encode() in station.output for text in messages)
        if not station.changed.wait_for(lambda: visible() or station.eof, 15) or not visible():
            raise AssertionError((messages, station.output[-1300:]))


def begin(stack, cli, folder, case, replay=()):
    # Reverse the caller on a second refusal path, keeping replay roles identical.
    calls = CALLS[::-1] if case in ("version", "cipher", "overflow", "cut-data") else CALLS
    relay = Relay(stack, calls, case, replay)
    a, b = [Chat(stack, cli, call, relay.ports[i], ["--pki", str(folder / f"{call}.json")])
            for i, call in enumerate(calls)]
    b.enter("/listen on")
    b.expect("Listening enabled", seconds=10)
    a.enter(f"/connect {calls[1]}")
    return a, b, relay


def reject_handshake(cli, folder, case):
    with ExitStack() as stack:
        a, b, relay = begin(stack, cli, folder, case)
        wait(b, "Connected at BW500")
        b.enter(DRAFT)
        wait(b, "wait for peer verification", DRAFT)
        relay.inject.set()
        for station in (a, b):
            wait(station, "Connected at BW500", "Disconnected")
            assert b"Verified peer:" not in station.output and b"Encryption enabled" not in station.output
        if case == "cut-hello":
            wait(b, "Incomplete incoming record discarded.")
        else:
            wait(b, "Verification failed" if case in ("tag", "overflow") else "Encryption failed")
        assert DRAFT.encode() not in a.output
        with b.changed:
            assert DRAFT.encode() in b.output[b.output.rfind(b"\x1b[2J"):]
        os.write(b.pty, b"\x15")  # Ctrl-U clears the retained draft.
        a.quit()
        b.quit()
    assert relay.original and relay.injected and not relay.pending and not relay.wire[1]
    bench["check_wire"](relay.wire[0], [DRAFT])
    assert DRAFT.encode() not in relay.injected
    print(f"PASS {case} handshake refused, draft retained, zero responder DATA", flush=True)


def accepted(cli, folder, a, b, calls, text):
    a.enter(text)
    wait(a, "Modem acknowledged queued text #1")
    wait(b, f"<{calls[0]:9} |E> {text}")
    proof = folder / ("control.proof" if text == OLD else "fresh.proof")
    b.enter(f"/proof {proof}")
    wait(b, "Saved signed message")
    verified = json.loads(bench["pki"](cli, "verify-chat", folder / f"{calls[1]}.json", proof))
    assert verified["message"]["sequence"] == 1 and verified["message"]["text"] == text
    b.enter("/ack")
    wait(a, "Peer received through #1")
    return json.loads(proof.read_bytes())["session"]


def check_exchange(cli, folder, case, replay=(), old_session=None):
    with ExitStack() as stack:
        a, b, relay = begin(stack, cli, folder, case, replay)
        calls = relay.calls
        bench["ready"](a, b, calls)
        relay.cut = 0
        if case == "fragmented":
            old_session = accepted(cli, folder, a, b, calls, OLD)
            assert len(relay.original) >= 2
            bench["disconnect"](a, b, calls)
        else:
            a.enter(NEW)
            wait(a, "Delivery unconfirmed. Nothing will be resent.")
            cause = "Incomplete incoming record discarded." if case == "cut-data" else "Encryption failed"
            wait(b, cause, f"{calls[0]} disconnected")
            assert b"Peer received through" not in a.output
            assert OLD.encode() not in b.output and NEW.encode() not in b.output
            proof = folder / "forbidden.proof"
            b.enter(f"/proof {proof}")
            wait(b, "Proof export failed")
            assert not proof.exists()
            if case == "replay":
                relay.cut = None
                for station in (a, b):
                    with station.changed:
                        station.output.clear()
                a.enter(f"/connect {calls[1]}")
                bench["ready"](a, b, calls)
                session = accepted(cli, folder, a, b, calls, FRESH)
                assert old_session and session != old_session
                assert OLD.encode() not in b.output and NEW.encode() not in b.output
                bench["disconnect"](a, b, calls)
            else:
                a.quit()
                b.quit()
    assert relay.original and relay.injected and not relay.pending
    for wire in (*relay.wire, relay.injected):
        bench["check_wire"](wire, [DRAFT, OLD, NEW, FRESH])
    print(f"PASS {case}, checked both DATA streams and proof outcome", flush=True)
    return tuple(relay.original), old_session


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--openssl", default="openssl")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable Python assertions")
    binary = shutil.which(args.openssl)
    if not binary:
        parser.error("provide OpenSSL 3.5 via --openssl")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="lw-pq-refusal-") as scratch:
        folder = Path(scratch).resolve() / "bench"
        bench["issue"](folder, Path(binary).absolute())
        bench["enroll"](args.cli, folder)
        for case in REFUSALS:
            print("Checking", case, flush=True)
            reject_handshake(args.cli, folder, case)
        replay, session = check_exchange(args.cli, folder, "fragmented")
        for case in ("corrupt", "cut-data", "replay"):
            check_exchange(args.cli, folder, case, replay, session)


if __name__ == "__main__":
    main()
