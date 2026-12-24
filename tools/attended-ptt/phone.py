"""One authenticated LAN operator, one attended action. No persistent listener."""

import argparse
import asyncio
import hashlib
import hmac
import http
import ipaddress
import json
import os
from pathlib import Path
import secrets
import re
import stat
import ssl
import time

from phone_http import Gateway
from ic7200 import require

PAGE = Path(__file__).with_name("phone.html")
LIVE = "DUMMY LOAD"
DRY = "NO RF"
HOLD = 1.5
GAP = 0.35


async def send(ws, op, mode, title, detail, **extra):
    await ws.send(json.dumps(dict(op=op, mode=mode, title=title, detail=detail, **extra)))


async def receive(ws, timeout):
    data = await asyncio.wait_for(ws.recv(), timeout)
    require(type(data) is str, "text required")
    value = json.loads(data)
    require(type(value) is dict and value.get("op") != "stop", "stopped")
    return value


class Hold:
    """One continuously held control. Missing, late or replayed replies fail closed."""

    def __init__(self):
        self.started = self.previous = None

    def observe(self, challenge, message, sent, now):
        require(
            (self.started is None or now - self.previous < GAP)
            and (self.started is None or now - sent < GAP)
            and type(message.get("held")) is bool
            and message == dict(op="heartbeat", challenge=challenge, held=message["held"]),
            "invalid or stale hold",
        )
        self.previous = sent
        if not message["held"] or now - sent >= GAP:
            require(self.started is None, "operator released")
            return False
        if self.started is None:
            self.started = now
        return now - self.started >= HOLD


async def beat(ws, hold):
    await asyncio.sleep(0.055)
    challenge = secrets.token_hex(12)
    sent = time.monotonic()
    await ws.send(json.dumps(dict(op="heartbeat", challenge=challenge)))
    message = await receive(ws, GAP if hold.started is not None else 3.0)
    return hold.observe(challenge, message, sent, time.monotonic()), sent


async def practice(ws):
    # This path never imports the hardware worker or opens any station device.
    await send(
        ws,
        "hold",
        DRY,
        "Practice · hold 3 seconds",
        "No keying or audio.\nRelease early to test cancellation.",
    )
    hold = Hold()
    while True:
        ready, _ = await beat(ws, hold)
        if ready and time.monotonic() - hold.started >= 3:
            print("Practice hold complete", flush=True)
            break
    await send(
        ws,
        "review",
        DRY,
        "Practice complete · let go",
        "Check RX. Tick the box and close this practice review.",
        eligible=False,
    )
    require(
        await receive(ws, 90) == dict(op="review", quiet=True, accept=False, readings=[]),
        "practice review incomplete",
    )
    receipt = secrets.token_hex(3).upper()
    await send(
        ws,
        "end",
        DRY,
        "Phone check passed",
        f"Practice receipt {receipt} · No PTT or playback.",
    )
    print("Practice reviewed", receipt, flush=True)


class Panel:
    def __init__(self, host, port, action):
        self.host = host + ":" + str(port)
        self.origin = "https://" + self.host
        self.action = action
        self.code = secrets.token_hex(8)
        self.claimed = False
        self.failures = 0
        self.done = asyncio.Event()
        self.success = False
        self.net = ipaddress.ip_network(host + "/24", strict=False)

    async def page(self, path, headers):
        if headers.get("Host") != self.host or self.claimed or self.done.is_set():
            return http.HTTPStatus.FORBIDDEN, [], b"Unavailable"
        if path != "/":
            return http.HTTPStatus.NOT_FOUND, [], b"Unknown"
        print(
            "Practice page requested" if self.action == "practice" else "Station page requested",
            flush=True,
        )
        nonce = secrets.token_hex(18)
        body = PAGE.read_text().replace("RANDOM", nonce).encode()
        policy = (
            "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; "
            f"connect-src 'self'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'"
        )
        return (
            http.HTTPStatus.OK,
            [
                ("Content-Type", "text/html; charset=utf-8"),
                ("Content-Security-Policy", policy),
                ("X-Content-Type-Options", "nosniff"),
                ("Cache-Control", "no-store"),
                ("Referrer-Policy", "no-referrer"),
            ],
            body,
        )

    async def handle(self, ws):
        owner = False
        try:
            require(ipaddress.ip_address(ws.remote_address[0]) in self.net, "off subnet")
            print("Local HTTPS pairing request", flush=True)
            data = await receive(ws, 5)
            if self.claimed or self.done.is_set():
                return
            if not (
                data.get("op") == "pair"
                and (
                    self.action not in ("reception-check", "check-review")
                    or data.get("ui") in ("antenna-v1", "operator-v3")
                )
                and (self.action != "operator-start" or data.get("ui") == "operator-v3")
                and (self.action not in ("dummy-pair-zero", "dummy-pair-five") or data.get("matched") == 1)
                and (self.action != "dummy-alc-one" or data.get("alcOne") == 1)
                and (self.action != "dummy-alc-muted" or data.get("mutedAlc") == 1)
                and (self.action != "dummy-alc" or data.get("silentAlc") == 1)
                and (self.action not in ("dummy-sweep", "sweep-review") or data.get("sweep") == 1)
                and isinstance(data.get("code"), str)
                and hmac.compare_digest(self.code.encode(), data["code"].encode())
            ):
                self.failures += 1
                print("Pairing declined", flush=True)
                if self.failures >= 4:
                    self.done.set()
                return
            self.claimed = owner = True
            self.code = ""
            print("Operator paired", flush=True)
            if self.action == "practice":
                await practice(ws)
            else:
                from phone_run import operate

                await operate(ws, self.action)
            self.success = True
        except Exception as exc:
            if owner:
                print("Panel stopped", type(exc).__name__, str(exc)[:140], flush=True)
                await send(
                    ws,
                    "end",
                    DRY if self.action == "practice" else "STOP",
                    "Stopped · check station",
                    "Verify RX and power. Review any lockout.",
                )
        finally:
            if owner:
                self.done.set()


def consume_pairing(path, action):
    """Consume an advance code only from a private single-use local file."""
    require(action == "reception-check", "advance pairing is for reception only")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        meta = os.fstat(fd)
        require(
            stat.S_ISREG(meta.st_mode)
            and meta.st_uid == os.getuid()
            and not meta.st_mode & 0o077
            and meta.st_nlink == 1
            and 0 <= time.time() - meta.st_mtime < 180,
            "invalid pairing file",
        )
        code = f.read(17)
        require(re.fullmatch(b"[0-9a-f]{16}", code), "bad pairing code")
        path.unlink()
    return code.decode("ascii")


async def run(args):
    addr = ipaddress.IPv4Address(args.bind)
    require(
        addr.is_loopback
        or any(
            addr in ipaddress.ip_network(net)
            for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
        ),
        "LAN address only",
    )
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    require(not args.key.stat().st_mode & 0o077, "private TLS key required")
    ctx.load_cert_chain(str(args.cert), str(args.key))
    fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(args.cert.read_text())).hexdigest()
    if args.action != "practice":
        require(not addr.is_loopback, "local network required")
        from station import trusted

        for name in (
            "phone.py",
            "phone.html",
            "phone_run.py",
            "phone_http.py",
            "supervisor.py",
            "station.py",
            "fragments.py",
            "telemetry.py",
            "ic7200.py",
            "client.py",
        ):
            trusted(PAGE.resolve().with_name(name))
    panel = Panel(str(addr), args.port, args.action)
    if args.pairing_file:
        panel.code = consume_pairing(args.pairing_file, args.action)
    gateway = Gateway(panel)
    server = await asyncio.start_server(
        gateway.connection,
        str(addr),
        args.port,
        ssl=ctx,
        ssl_handshake_timeout=5,
        limit=16384,
    )
    async with server:
        print(panel.origin, args.action, "SHA256", fingerprint, flush=True)
        if not args.pairing_file:
            print("Pair once", panel.code, flush=True)
        try:
            if args.action in ("operator-start", "dummy-sweep", "dummy-alc-one", "dummy-alc",
                               "dummy-alc-muted", "dummy-pair-zero", "dummy-pair-five"):
                await panel.done.wait()
            else:
                await asyncio.wait_for(panel.done.wait(), 480 if args.action == "practice" else 240)
        except asyncio.TimeoutError:
            panel.done.set()
            print("Panel expired", flush=True)
        await asyncio.sleep(0.3)  # flush the final HTTPS response
    return panel.success


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=[
            "practice",
            "dummy-silent",
            "dummy-frame",
            "dummy-sweep",
            "dummy-alc-one",
            "dummy-pair-zero",
            "dummy-pair-five",
            "dummy-alc",
            "dummy-alc-muted",
            "sweep-review",
            "review",
            "reception-check",
            "check-review",
            "operator-start",
        ],
    )
    parser.add_argument("--pairing-file", type=Path)
    parser.add_argument("--bind", required=True)
    parser.add_argument("--port", type=int, default=8743)
    parser.add_argument("--cert", type=Path, required=True)
    parser.add_argument("--key", type=Path, required=True)
    os.umask(0o077)
    raise SystemExit(0 if asyncio.run(run(parser.parse_args())) else 1)


if __name__ == "__main__":
    main()
