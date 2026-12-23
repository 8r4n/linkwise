"""Finite 40 m and 20 m impedance measurements. See README.md before use."""
import argparse
import csv
import datetime as dt
import fcntl
import math
import os
from pathlib import Path
import re
import select
import termios
import time
import tty

# Label, first frequency (Hz), step (Hz), number of intervals.
SCANS = (("40m", 7000000, 2000, 150), ("40m-center", 7095000, 500, 20),
         ("20m", 14000000, 2000, 175), ("20m-center", 14101500, 500, 20))


def device():
    matches = []
    for node in Path('/sys/class/tty').glob('ttyUSB*'):
        parent = (node / 'device').resolve().parent.parent
        try:
            ids = tuple((parent / name).read_text().strip()
                        for name in ('idVendor', 'idProduct', 'product'))
        except FileNotFoundError:
            continue
        if ids == ('0403', '6001', 'RigExpert AA-600'):
            matches.append(Path('/dev') / node.name)
    if len(matches) != 1:
        raise RuntimeError('Expected exactly one RigExpert AA-600 via FTDI')
    return matches[0]


class Link:
    def __init__(self, fd):
        self.fd = fd
        self.buf = bytearray()

    def send(self, cmd):
        data = (cmd + '\r').encode('ascii')
        if os.write(self.fd, data) != len(data):
            raise IOError('Short write')

    def read(self, deadline):
        while True:
            self.buf = self.buf.lstrip(b'\r\n')
            end = re.search(b'[\r\n]', self.buf)
            if end:
                line = self.buf[:end.start()].decode('ascii').strip()
                del self.buf[:end.end()]
                return line
            wait = deadline - time.monotonic()
            if wait <= 0 or not select.select([self.fd], [], [], wait)[0]:
                raise TimeoutError('Check PC mode. Partial reply %r' % self.buf[:70])
            block = os.read(self.fd, 1024)
            if not block:
                raise IOError('Analyzer disconnected')
            self.buf.extend(block)
            if len(self.buf) > 4096:
                raise IOError('Bad analyzer framing')

    def command(self, cmd):
        self.send(cmd)
        reply = self.read(time.monotonic() + 2)
        if reply != 'OK':
            raise IOError('%s returned %r' % (cmd, reply))

    def identify(self):
        self.send('VER')
        version = self.read(time.monotonic() + 3)
        if not re.fullmatch(r'(?:RigExpert )?AA-600\s+[\w. -]+', version):
            raise IOError('Unexpected model reply %r' % version)
        if self.read(time.monotonic() + 2) != 'OK':
            raise IOError('Missing VER acknowledgment')
        return version


def connect(fd):
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    fcntl.ioctl(fd, termios.TIOCEXCL)
    tty.setraw(fd)
    cfg = termios.tcgetattr(fd)
    cfg[2] = termios.CREAD | termios.CLOCAL | termios.CS8
    cfg[4] = cfg[5] = termios.B38400
    termios.tcsetattr(fd, termios.TCSANOW, cfg)
    time.sleep(.15)
    termios.tcflush(fd, termios.TCIFLUSH)
    return Link(fd)


def swr(r, x):
    if not math.isfinite(r) or not math.isfinite(x) or r <= 0:
        raise ValueError('Invalid impedance')
    gamma = abs((complex(r, x) - 50) / (complex(r, x) + 50))
    return (1 + gamma) / (1 - gamma)


def capture(link, plan):
    label, start, step, intervals = plan
    span = intervals * step
    rows = []
    try:
        link.command('ON')
        link.command('FQ%d' % (start + span // 2))
        link.command('SW%d' % span)
        link.send('FRX%d' % intervals)
        deadline = time.monotonic() + 30
        for _ in range(intervals + 1):
            line = link.read(min(deadline, time.monotonic() + 3))
            if line in ('OK', 'ERROR'):
                raise ValueError('Incomplete scan after %d samples' % len(rows))
            rows.append(line)
        if link.read(min(deadline, time.monotonic() + 3)) != 'OK':
            raise ValueError('Missing end of sweep')
    except BaseException:
        # A character aborts FRX. Clear any pending data before requesting OFF.
        link.send('')
        time.sleep(.2)
        termios.tcflush(link.fd, termios.TCIFLUSH)
        link.buf.clear()
        raise
    finally:
        link.command('OFF')
        print(label, 'OFF acknowledged', flush=True)
    return rows


def parse(plan, rows):
    label, start, step, intervals = plan
    if len(rows) != intervals + 1:
        raise ValueError('Invalid count')
    for i, row in enumerate(rows):
        freq, r, x = map(float, row.split(','))
        hz = round(freq * 1e6)
        if abs(hz - (start + i * step)) > 1:
            raise ValueError('Unexpected frequency at %s point %d: %s' % (label, i, row))
        yield label, hz, r, x, round(swr(r, x), 5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--isolated-antenna', type=Path, metavar='NEW_DIRECTORY',
                        help='confirm isolated antenna and start four sweeps')
    parser.add_argument('--centers-only', action='store_true',
                        help='omit wide scans during an isolated measurement')
    args = parser.parse_args()
    out = args.isolated_antenna
    if args.centers_only and out is None:
        parser.error('--centers-only requires --isolated-antenna')
    path = device()
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        if device() != path or os.fstat(fd).st_rdev != path.stat().st_rdev:
            raise IOError('Device changed')
        link = connect(fd)
        version = link.identify()
        print(path, version, flush=True)
        if out is None:
            return
        out.mkdir(mode=0o700)
        (out / 'instrument.txt').write_text(version + '\n')
        data = []
        for plan in SCANS:
            if args.centers_only and not plan[0].endswith('-center'):
                continue
            stamp = dt.datetime.now(dt.timezone.utc).isoformat()
            raw = capture(link, plan)
            (out / (plan[0] + '.txt')).write_text(stamp + '\n' + '\n'.join(raw) + '\n')
            points = list(parse(plan, raw))
            print(plan[0], len(points), 'middle sample', points[len(points)//2],
                  'minimum', min(points, key=lambda row: row[-1]), flush=True)
            data.extend(points)
        with (out / 'impedance.csv').open('x', newline='') as stream:
            writer = csv.writer(stream, lineterminator='\n')
            writer.writerow(('scan', 'frequency_hz', 'r_ohm', 'x_ohm', 'swr_50'))
            writer.writerows(data)
    finally:
        os.close(fd)


if __name__ == '__main__':
    main()
