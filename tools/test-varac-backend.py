#!/usr/bin/env python3
"""Exercise synthetic client commands and raw DATA through two virtual BW500 modems."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import re
import secrets
import select
import socket
import subprocess
import threading
import time


spec = importlib.util.spec_from_file_location(
    "waveform_bench", Path(__file__).with_name("test-virtual-bw500.py")
)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def check(actual, expected):
    if actual != expected:
        raise AssertionError(f"expected {expected!r}, received {actual!r}")


def negative_control():
    """The same comparison used for real DATA must catch a one-byte mutation."""
    try:
        check(b"3 abc", b"3 abz")
    except AssertionError:
        return
    raise AssertionError("mutated record passed the DATA check")


def relay(source, destination):
    try:
        while True:
            destination.sendall(bench.waveform(source))
    except (OSError, EOFError):
        # Closing a host socket ends the waveform attachment too.
        pass


def reserve_pair():
    # The alternate command and DATA ports are explicit on the daemon CLI.
    # Keep both reservations until distinct numbers have been selected.
    with socket.socket() as cmd, socket.socket() as data:
        for sock in (cmd, data):
            sock.bind(("127.0.0.1", 0))
        return [cmd.getsockname()[1], data.getsockname()[1]]


class Station:
    def __init__(self, stack, modem, profile, call, varac, dual=False):
        self.call = call
        self.varac = varac
        argv = [modem, "--serve-virtual-bw500", call, profile]
        self.alternate = reserve_pair() if dual else []
        if dual:
            argv.extend(["--varac-ports", *map(str, self.alternate)])
        elif varac:
            argv.extend(["--host-profile", "varac-v1"])
        proc = stack.enter_context(subprocess.Popen(
            [*argv, "0", "0", "0"], stdout=subprocess.PIPE, text=True
        ))
        stack.callback(proc.kill)
        if not select.select([proc.stdout], [], [], 15)[0]:
            raise TimeoutError("modem startup timed out")
        self.ports = [int(p) for p in re.findall(r"127\.0\.0\.1:(\d+)", proc.stdout.readline())]
        if len(self.ports) != 3:
            raise RuntimeError("modem did not announce its three virtual BW500 sockets")
        self.attach(stack)

    def attach(self, stack):
        ports = self.ports
        if self.varac and self.alternate:
            ports = self.alternate + [self.ports[2]]
        self.cmd, self.data, self.audio = bench.connect_station(stack, ports)
        self.cmd.settimeout(45)
        self.data.settimeout(45)
        self.audio.settimeout(45)

    def expect(self, expected):
        reply = bench.read_line(self.cmd)
        while reply == b"IAMALIVE\r":
            reply = bench.read_line(self.cmd)
        check(reply, expected)

    def command(self, request, response=b"OK\r"):
        self.cmd.sendall(request.encode("ascii") + b"\r")
        self.expect(response)

    def setup(self):
        # Split VERSION and coalesce several commands, including two malformed ones.
        self.cmd.sendall(b"VER")
        self.cmd.sendall(b"SION\rBW500\r\xff\r" + b"A" * 513 + b"\rLISTEN OFF\r")
        suffix = b" VARAC-V1" if self.varac else b""
        self.expect(b"VERSION LINKWISE VIRTUAL BW500" + suffix + b"\r")
        for response in (b"OK\r", b"WRONG\r", b"WRONG\r", b"OK\r"):
            self.expect(response)
        if self.varac:
            # A fresh attachment must not inherit the last owner's accepted MYCALL.
            for invalid in ("MYCALL N0BAD N0BAD-T", "CHAT ON", "LISTEN ON",
                            f"CONNECT {self.call} N0DST"):
                self.command(invalid, b"WRONG\r")
        self.command(f"MYCALL {self.call}")
        profile_reply = b"OK\r" if self.varac else b"WRONG\r"
        self.command(f"MYCALL {self.call} {self.call}-T", profile_reply)
        self.command("CHAT ON", profile_reply)
        self.command("CHAT OFF", profile_reply)
        for invalid in (
            f"MYCALL {self.call} N0BAD-T", "MYCALL N0BAD", "CONNECT N0BAD BB2BB",
            "CHAT MAYBE", "LISTEN CQ", "IGNOREKISSDCD ON", "BW2300", "WINLINK SESSION",
        ):
            self.command(invalid, b"WRONG\r")
        if select.select([self.audio, self.data], [], [], 0.1)[0]:
            raise AssertionError("unexpected waveform or DATA during startup")

    def reject_competitor(self):
        for port in self.ports[:2] + self.alternate:
            with socket.create_connection(("127.0.0.1", port), timeout=5) as stream:
                check(stream.recv(1), b"")

    def listen(self, enabled):
        self.command(("CHAT " if self.varac else "LISTEN ") + ("ON" if enabled else "OFF"))

    def transfer(self, target, payload):
        # Read the first receipt before supplying the rest, guaranteeing two host reads.
        self.data.sendall(payload[:1])
        self.expect(b"BUFFER 1\r")
        self.data.sendall(payload[1:])
        check(bench.read_exact(target.data, len(payload)), payload)
        remaining = len(payload)
        self.expect(f"BUFFER {remaining}\r".encode())
        while remaining:
            line = bench.read_line(self.cmd)
            if line == b"IAMALIVE\r":
                continue
            match = re.fullmatch(rb"BUFFER (\d+)\r", line)
            if not match or int(match[1]) >= remaining:
                raise AssertionError(f"invalid drain from {remaining} bytes to {line!r}")
            remaining = int(match[1])


def interrupt(stack, caller, peer):
    # Withhold the entire transfer on the virtual cable. Losing either required
    # channel must retire the pair, including any unacknowledged bytes.
    bench.establish_bw500(
        (caller.cmd, caller.data, caller.audio), (peer.cmd, peer.data, peer.audio),
        peer.call, caller.call,
    )
    caller.data.sendall(b"stale")
    caller.expect(b"BUFFER 5\r")
    for station, lost, mate in ((caller, caller.cmd, caller.data), (peer, peer.data, peer.cmd)):
        station.audio.settimeout(8)
        lost.shutdown(socket.SHUT_RDWR)
        check(mate.recv(1), b"")
        while station.audio.recv(4096):
            pass
        if station.alternate:
            station.varac = not station.varac
        station.attach(stack)
        station.setup()
        station.reject_competitor()
    print("Recovered both host pairs after command and DATA loss", flush=True)


def exchange(caller, peer):
    caller.listen(False)
    peer.listen(True)
    caller.command(f"CONNECT {caller.call} {peer.call}")
    connected = f"CONNECTED {caller.call} {peer.call} 500\r".encode()
    caller.expect(connected)
    peer.expect(connected)
    caller.command("LISTEN ON", b"WRONG\r")
    peer.command("CHAT OFF", b"WRONG\r")
    caller.transfer(peer, b"5 Ready")
    peer.transfer(caller, b"6 Signed")
    time.sleep(0.3)  # Past the batching window. No extra caller text to elicit the reply.
    peer.transfer(caller, b"10 Idle reply")
    caller.transfer(peer, b"256 " + bytes(range(256)) + b"3 End")
    if select.select([caller.data, peer.data], [], [], 0.2)[0]:
        raise AssertionError("unexpected duplicate DATA")
    caller.command("DISCONNECT")
    caller.expect(b"DISCONNECTED\r")
    peer.expect(b"DISCONNECTED\r")
    print(f"{caller.call} to {peer.call} passed idle reply, binary DATA and disconnect", flush=True)


def check_capabilities(modem):
    report = json.loads(subprocess.check_output([modem, "--host-capabilities"], timeout=10))
    check(report["schema_version"], 1)
    check(report["default"], "linkwise-v1")
    profiles = {p["name"]: p for p in report["profiles"]}
    check(profiles["varac-v1"]["bandwidths_hz"], [500])
    for name, chat in (("linkwise-v1", False), ("varac-v1", True)):
        check(profiles[name]["chat_listen_alias"], chat)
        for feature in ("stock_varac_qualified", "live_kiss_endpoint", "listen_cq"):
            check(profiles[name][feature], False)


def managed(modem, profile, name):
    """The private reservation fixes the dialect before a host can connect."""
    with ExitStack() as stack:
        proc = stack.enter_context(subprocess.Popen(
            [modem, "--serve-managed-virtual-bw500", "AA1AA", profile, "--host-profile", name],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        ))
        stack.callback(proc.kill)
        key = secrets.token_hex(32).encode() + b"\n"
        proc.stdin.write(key)
        proc.stdin.flush()
        if not select.select([proc.stdout], [], [], 10)[0]:
            raise AssertionError("no managed readiness record")
        ports = json.loads(proc.stdout.readline())

        def connect(channel):
            port = ports[channel + "_port"]
            return stack.enter_context(socket.create_connection(("127.0.0.1", port), timeout=5))

        rejected = connect("control")
        rejected.sendall(secrets.token_hex(32).encode() + b"\n")
        check(rejected.recv(1), b"")
        command = connect("control")
        audio = connect("audio")
        data = connect("data")
        audio.sendall(key)
        data.sendall(key)
        command.sendall(key + b"VERSION\rCHAT ON\rMYCALL N0BAD\rCHAT ON\r"
                         b"MYCALL AA1AA AA1AA-T\rCHAT ON\rCHAT OFF\r")
        expected = b"VERSION LINKWISE VIRTUAL BW500"
        if name == "varac-v1":
            expected += b" VARAC-V1\r" + b"WRONG\r" * 3 + b"OK\r" * 3
        else:
            expected += b"\r" + b"WRONG\r" * 6
        check(bench.read_exact(command, len(expected)), expected)
        command.shutdown(socket.SHUT_RDWR)
        check(data.recv(1), b"")
        check(proc.wait(timeout=6), 0)
    print(f"Passed managed {name} reservation, identity and release", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("modem", type=Path)
    parser.add_argument("profile", type=Path)
    parser.add_argument("--baseline-only", action="store_true",
                        help="run two default interfaces against a pre-profile build")
    parser.add_argument("--cycles", type=int, default=1,
                        help="number of consecutive round trips per caller role")
    args = parser.parse_args()
    if args.cycles < 1:
        parser.error("--cycles must be positive")
    if not __debug__:
        parser.error("use Python with assertions enabled")
    negative_control()
    print("modem", sha256(args.modem.read_bytes()).hexdigest())
    print("profile", sha256(args.profile.read_bytes()).hexdigest())
    if not args.baseline_only:
        check_capabilities(args.modem)
        for name in ("varac-v1", "linkwise-v1"):
            managed(args.modem, args.profile, name)
        bad = subprocess.run(
            [args.modem, "--serve-virtual-bw500", "AA1AA", args.profile,
             "--host-profile", "unknown", "0", "0", "0"],
            capture_output=True, timeout=10,
        )
        if bad.returncode <= 0 or b"127.0.0.1:" in bad.stdout:
            raise AssertionError("unknown profile did not fail cleanly")
        with ExitStack() as stack:
            single = Station(stack, args.modem, args.profile, "AA1AA", True)
            single.setup()
            single.reject_competitor()
    with ExitStack() as stack:
        dual = not args.baseline_only
        a = Station(stack, args.modem, args.profile, "AA1AA", dual, dual=dual)
        b = Station(stack, args.modem, args.profile, "BB2BB", False, dual=dual)
        a.setup()
        b.setup()
        a.reject_competitor()
        b.reject_competitor()
        interrupt(stack, a, b)
        if dual:
            interrupt(stack, b, a)
        for source, destination in ((a, b), (b, a)):
            threading.Thread(target=relay, args=(source.audio, destination.audio), daemon=True).start()
        for _ in range(args.cycles):
            exchange(a, b)
            exchange(b, a)
    mode = "default" if args.baseline_only else "varac-v1 and default"
    print(f"Passed synthetic host regression for {mode}. No stock application was run.")


if __name__ == "__main__":
    main()
