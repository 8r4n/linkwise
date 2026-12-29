"""Off-only APC bench utility. See README.md before connecting a load."""

import argparse
import json
import os
from pathlib import Path
import re
import socket
import stat
import sys
import time

USB_ROOT = Path("/sys/bus/usb/devices")
SERVER = ("127.0.0.1", 3493)
SERIAL = re.compile(r"[A-Za-z0-9-]{6,40}")
MODELS = {"Back-UPS ES 550", "Back-UPS ES 550G", "BE550G", "Back-UPS 550"}


class Refused(Exception):
    """A local prerequisite failed before sending the switching command."""


def usb_serial():
    devices = [p.parent for p in USB_ROOT.glob("*/idVendor")
               if p.read_text().strip().lower() == "051d"]
    if len(devices) != 1:
        raise Refused("Expected exactly one APC USB device, found %d" % len(devices))
    device = devices[0]
    if (device / "idProduct").read_text().strip().lower() != "0002":
        raise Refused("Unqualified APC USB product ID")
    serial = (device / "serial").read_text().strip()
    if not SERIAL.fullmatch(serial):
        raise Refused("Missing or unsupported USB serial")
    return serial


def read_profile(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o077 or info.st_size > 2048):
            raise Refused("Use a private regular profile owned by this user (0600)")
        data = json.loads(source.read(2049))
    if (not isinstance(data, dict) or set(data) != {"serial", "password", "dedicated_bank"}
            or data["dedicated_bank"] is not True
            or not isinstance(data["serial"], str) or not SERIAL.fullmatch(data["serial"])
            or not isinstance(data["password"], str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{24,64}", data["password"])):
        raise Refused("Invalid profile or dedicated bank unconfirmed")
    return data


class Nut:
    """One bounded connection to a local, dedicated upsd. No command retries."""

    def __init__(self, sock):
        self.sock = sock
        self.deadline = time.monotonic() + 3
        self.buffer = b""
        self.attempted = False

    def bound(self):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise socket.timeout()
        self.sock.settimeout(remaining)

    def send(self, line):
        self.bound()
        self.sock.sendall((line + "\n").encode("ascii"))

    def line(self):
        while b"\n" not in self.buffer:
            self.bound()
            part = self.sock.recv(1024)
            if not part or len(self.buffer) + len(part) > 8192:
                raise Refused("Lost or oversized NUT response")
            self.buffer += part
        line, self.buffer = self.buffer.split(b"\n", 1)
        return line.decode("ascii").rstrip("\r")

    def expect(self, value):
        if self.line() != value:
            raise Refused("NUT rejected the request or returned unexpected data")

    def var(self, name):
        self.send("GET VAR bench " + name)
        match = re.fullmatch('VAR bench ' + re.escape(name) + r' "([^"\\]*)"', self.line())
        if not match:
            raise Refused("Missing or stale NUT variable " + name)
        return match[1].strip()

    def check(self, serial):
        self.send("LIST UPS")
        self.expect("BEGIN LIST UPS")
        if not self.line().startswith('UPS bench "'):
            raise Refused("Expected a dedicated NUT instance with alias bench")
        self.expect("END LIST UPS")
        for name, expected in (("driver.name", "usbhid-ups"), ("ups.vendorid", "051d"),
                               ("ups.productid", "0002"), ("ups.serial", serial)):
            if self.var(name) != expected:
                raise Refused("Unexpected NUT device at " + name)
        model = self.var("ups.model")
        if model not in MODELS:
            raise Refused("Unqualified UPS model")
        self.send("LIST CMD bench")
        self.expect("BEGIN LIST CMD bench")
        available = False
        for _ in range(128):
            line = self.line()
            if line == "END LIST CMD bench":
                break
            if not re.fullmatch(r"CMD bench [A-Za-z0-9._-]+", line):
                raise Refused("Unexpected NUT command list")
            available |= line == "CMD bench load.off"
        else:
            raise Refused("Incomplete NUT command list")
        if not available:
            raise Refused("Immediate load.off unavailable")
        status = self.var("ups.status").split()
        if len({"OL", "OB"}.intersection(status)) != 1 or set(status).intersection(
                {"OFF", "BYPASS", "FSD", "WAIT"}):
            raise Refused("UPS output state unsuitable for this procedure")
        return model

    def cut(self, profile):
        self.send("USERNAME bench_cut")
        self.expect("OK")
        self.send("PASSWORD " + profile["password"])
        self.expect("OK")
        if usb_serial() != profile["serial"] or self.var("ups.serial") != profile["serial"]:
            raise Refused("Device changed during preflight")
        self.attempted = True
        self.send("INSTCMD bench load.off")
        self.expect("OK")


def run(profile_path=None):
    client = None
    try:
        profile = read_profile(profile_path) if profile_path is not None else None
        serial = usb_serial()
        if profile and serial != profile["serial"]:
            raise Refused("Profile does not match the attached UPS")
        with socket.create_connection(SERVER, timeout=1) as sock:
            client = Nut(sock)
            model = client.check(serial)
            if profile:
                client.cut(profile)
                return 0, "off_request_accepted", "Verify AC and DC loss locally"
            return 0, "inspect_only", model + " advertises load.off"
    except (OSError, ValueError, Refused, KeyboardInterrupt) as exc:
        if client and client.attempted:
            return 3, "outcome_unknown", "Check power locally now. Do not retry blindly"
        reason = str(exc) if isinstance(exc, Refused) else type(exc).__name__
        return 2, "no_command_sent", reason


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("inspect", help="check USB and local NUT without switching")
    cut = actions.add_parser("cut", allow_abbrev=False, help="request whole-bank power off")
    cut.add_argument("--profile", type=Path, required=True)
    cut.add_argument("--confirm-whole-bank-off", action="store_true", required=True)
    args = parser.parse_args()
    code, outcome, detail = run(args.profile if args.action == "cut" else None)
    print(json.dumps(dict(outcome=outcome, detail=detail, power_verified=False)))
    return code


if __name__ == "__main__":
    sys.exit(main())
