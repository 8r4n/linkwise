#!/usr/bin/env python3
"""Replay negotiated DATA query races on two loopback modems. See test-bw500-query.md."""

import argparse
from contextlib import ExitStack
from pathlib import Path
import re
import runpy
from select import select
import subprocess

bench = runpy.run_path(str(Path(__file__).with_name("test-virtual-bw500.py")))
waveform, line, read_exact = (bench[k] for k in ("waveform", "read_line", "read_exact"))
CASES = ("crossed", "late", "duplicate", "missing", "rising", "recover", "long", "double-loss")


def station(stack, args, call):
    ceiling = "13" if args.case == "rising" else "4"
    child = subprocess.Popen(
        [args.modem, "--serve-virtual-bw500", call, args.profile, "--through-level",
         ceiling, args.tone, "0", "0", "0"], stdout=subprocess.PIPE, text=True
    )

    def stop():
        child.terminate()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
        child.stdout.close()

    stack.callback(stop)
    ports = re.findall(r"127\.0\.0\.1:(\d+)", child.stdout.readline())
    if len(ports) != 3:
        raise RuntimeError("virtual modem did not advertise three loopback ports")
    station = bench["connect_station"](stack, list(map(int, ports)))
    for stream in station:
        stream.settimeout(15)
    return station


def buffer_size(sender, size):
    notice = line(sender[0])
    assert notice == f"BUFFER {size}\r".encode(), notice


def begin(sender, peer, payload, caller):
    sender[1].sendall(payload)
    buffer_size(sender, len(payload))
    for source, dest in [(sender, peer), (peer, sender)] * (2 if caller else 1):
        dest[2].sendall(waveform(source[2]))


def read_wave(station, expected):
    frame = waveform(station[2])
    samples = (len(frame) - 4) // 4
    assert samples == expected, (samples, expected)
    return frame


def query(sender, peer, *, long=False, closing=False):
    peer[2].sendall(read_wave(sender, 65568 if long else 32800))
    return read_wave(peer, 22560 if closing else 65568)


def expect_unresolved(sender, peer):
    notice = line(sender[0])
    assert notice == b"DISCONNECTED\r", notice
    assert not select([peer[1]], [], [], 0.3)[0], "unexpected host delivery"


def withhold(sender, peer, case):
    if case == "rising":
        peer[2].sendall(waveform(sender[2]))
        sender[2].sendall(read_wave(peer, 16416))
        buffer_size(sender, 457)
    peer[2].sendall(waveform(sender[2]))
    direct = read_wave(peer, 16416)
    old = None if case == "missing" else query(sender, peer)
    sender[2].sendall(old if case == "duplicate" else direct)
    buffer_size(sender, 367 if case == "rising" else 87)

    # Erase the whole following DATA. Neither an unsolicited control nor
    # the reply to a prior query can prove delivery of these bytes.
    read_wave(sender, 197969 if case == "rising" else 205825)
    if case == "crossed":
        sender[2].sendall(old)
    for length in (32800, 65568):
        request = read_wave(sender, length)
        if old is None:
            peer[2].sendall(request)
            assert not select([peer[2]], [], [], 1)[0], "peer reused the wrong verdict"
        elif length == 32800 and case != "crossed":
            sender[2].sendall(old)
    expect_unresolved(sender, peer)


def recover(sender, peer, case, payload):
    # Two full level-4 overs of 43 bytes followed by a one-byte close.
    for number, remaining in enumerate((44, 1, 0), 1):
        peer[2].sendall(waveform(sender[2]))
        reply = read_wave(peer, 16416 if remaining else 22560)
        if case != "long" or number == 2:
            reply = query(sender, peer, closing=not remaining)
            if case != "recover" or number == 2:
                if case == "recover":
                    sender[2].sendall(reply)
                reply = query(sender, peer, long=True)
        sender[2].sendall(reply)
        if case == "double-loss" and number == 2:
            return expect_unresolved(sender, peer)
        buffer_size(sender, remaining)
    assert read_exact(peer[1], len(payload)) == payload
    assert not select([peer[1]], [], [], 0.3)[0], "duplicate host delivery"


def run(stack, args):
    a, b = (station(stack, args, name) for name in ("AA1AA", "BB2BB"))
    bench["establish_bw500"](a, b, "BB2BB", "AA1AA")
    if args.reverse:
        begin(a, b, b"X", True)
        b[2].sendall(waveform(a[2]))
        a[2].sendall(read_wave(b, 22560))
        buffer_size(a, 0)
        assert read_exact(b[1], 1) == b"X"
        a, b = b, a
    recovery = args.case in ("recover", "long", "double-loss")
    size = 87 if recovery else 500 if args.case == "rising" else 130
    payload = bytes(i % 251 for i in range(size))
    begin(a, b, payload, not args.reverse)
    if recovery:
        recover(a, b, args.case, payload)
    else:
        withhold(a, b, args.case)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("modem")
    parser.add_argument("profile")
    parser.add_argument("tone")
    parser.add_argument("case", choices=CASES)
    parser.add_argument("--reverse", action="store_true", help="send from the responder")
    if not __debug__:
        parser.error("enable Python assertions")
    options = parser.parse_args()
    with ExitStack() as stack:
        run(stack, options)
    print("PASS", options.case, "responder" if options.reverse else "caller")
