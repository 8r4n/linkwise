"""Linux IC-7200 CI-V transport. Running this file performs queries only."""

import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import select
import struct
import termios as tty
import time
import tty as raw

# IC-7200 instruction manual, control commands pp. 89-91.
READS = dict(
    model="1900",
    ptt="1c00",
    frequency="03",
    mode="04",
    split="0f",
    data="1a04",
    power="140a",
    dial_lock="1650",
    vox="1646",
    compressor="1644",
    tuner="1c01",
    auto_tune="1a0321",
    ptt_tune="1a0322",
    normal_input="1a0323",
    data_input="1a0324",
    usb_gain="1a0325",
    forward="1511",
    swr="1512",
    alc="1513",
    rawstr="1502", agc="1612", rf_gain="1402", preamp="1602", att="11",
    sql="1403", width="1a02", pbt_in="1407", pbt_out="1408",
    nr="1640", nb="1622", anf="1641", mn="1648", nr_level="1406", nb_level="1412",
)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def bcd(raw):
    require(len(raw) == 4 and raw.isdecimal() and int(raw) <= 255, "invalid meter BCD")
    return int(raw)


class Radio:
    def __init__(self, fd):
        self.fd = fd

    def _exchange(self, query, write=False):
        command = bytes.fromhex(query)
        frame = b"\xfe\xfe\x76\xe0" + command + b"\xfd"
        end = time.monotonic() + 0.095
        tty.tcflush(self.fd, tty.TCIFLUSH)
        require(os.write(self.fd, frame) == len(frame), "short CI-V write")
        buf = b""
        while time.monotonic() < end:
            ready = select.select([self.fd], [], [], max(0, end - time.monotonic()))[0]
            if not ready:
                break
            chunk = os.read(self.fd, 128)
            require(chunk and len(buf) + len(chunk) <= 256, "CI-V disconnected or overflow")
            buf += chunk
            while b"\xfd" in buf:
                item, buf = buf.split(b"\xfd", 1)
                if item == frame[:-1]:
                    continue
                require(item.startswith(b"\xfe\xfe\xe0\x76"), "wrong CI-V address")
                reply = item[4:]
                require(time.monotonic() < end and not buf, "late or ambiguous CI-V reply")
                if write:
                    require(reply == b"\xfb", "PTT command not acknowledged")
                    return
                if reply == b"\xfa":
                    raise ValueError("rejected query " + query)
                require(
                    reply.startswith(command) and len(reply) > len(command),
                    "unexpected CI-V response " + query,
                )
                return reply[len(command) :].hex()
        raise TimeoutError("CI-V timeout " + query)

    def read(self, field):
        return self._exchange(READS[field])

    def asserted(self):
        data = self.read("ptt")
        require(data in ("00", "01"), "invalid PTT reply")
        return data == "01"

    def drive(self, asserted):
        self._exchange("1c0001" if asserted else "1c0000", write=True)


def devices():
    (serial,) = Path("/dev/serial/by-id").glob("usb-Silicon_Labs_*IC-7200_*-if00-port0")
    port = serial.resolve(strict=True)
    interface = (Path("/sys/class/tty") / port.name / "device").resolve(strict=True)
    hub = interface.parents[2]
    (codec,) = [
        c
        for c in Path("/sys/class/sound").glob("card[0-9]*")
        if (c / "id").read_text().strip() == "CODEC"
    ]
    audio = (codec / "device").resolve(strict=True).parent
    require(
        audio.parent == hub
        and (audio / "idVendor").read_text().strip() == "08bb"
        and (audio / "idProduct").read_text().strip() == "2901",
        "unpaired codec",
    )
    return serial, codec, hashlib.sha256(serial.name.encode()).hexdigest()


@contextlib.contextmanager
def connection():
    serial, codec, identity = devices()
    fd = os.open(serial, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.ioctl(fd, tty.TIOCEXCL)
        try:
            fcntl.ioctl(fd, tty.TIOCMBIC, struct.pack("I", tty.TIOCM_DTR | tty.TIOCM_RTS))
            raw.setraw(fd, tty.TCSANOW)
            attrs = tty.tcgetattr(fd)
            attrs[4] = attrs[5] = tty.B19200
            attrs[2] |= tty.CLOCAL | tty.CREAD
            attrs[2] &= ~tty.CRTSCTS
            tty.tcsetattr(fd, tty.TCSANOW, attrs)
            time.sleep(0.2)
            require(os.fstat(fd).st_rdev == serial.stat().st_rdev, "port changed")
            yield Radio(fd), codec, identity
        finally:
            fcntl.ioctl(fd, tty.TIOCNXCL)
    finally:
        os.close(fd)


def inspect():
    with connection() as (radio, codec, identity):
        require(not radio.asserted(), "expected RX")
        print(json.dumps(dict(device_sha256=identity, codec=codec.name)))
        values = {}
        for key in READS:
            try:
                values[key] = radio.read(key)
            except (OSError, ValueError) as exc:
                values[key] = str(exc)
        print(json.dumps(values))
        require(not radio.asserted(), "RX unavailable")


if __name__ == "__main__":
    inspect()
