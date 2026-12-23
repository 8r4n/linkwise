"""Attended operator channel. Only the separate MCP client can request keying."""

import asyncio
import json
import multiprocessing
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
import time

from ic7200 import connection, require
from phone import GAP, Hold, LIVE, beat, receive, send
from station import CHECK, Journal, ROOT, trusted, validate
from supervisor import confirm_recovery_rx, prepare, readings, run_armed

CLIENT = Path(__file__).resolve().with_name("client.py")


def bench(p, action):
    validate(p)
    require(
        action in ("dummy-silent", "dummy-frame") and p["purpose"] == action,
        "bench stage mismatch",
    )
    require(
        p["power_code"] == 0
        and p["release_ms"] <= 500
        and p["max_forward_code"] <= 83
        and p["max_swr_code"] <= 80
        and p["gain_permille"] <= 100,
        "bench limits",
    )


def authorize(p, action):
    if action == CHECK:
        require(p["purpose"] == CHECK, "expected reception profile")
        validate(p)
    else:
        bench(p, action)


def summary(p):
    if p["purpose"] == CHECK:
        return (
            f"{p['frame_id']} · {p['dial_hz'] / 1e6:.6f} MHz USB · "
            f"{(p['dial_hz'] + 1500) / 1e6:.6f} MHz center\n"
            f"Minimum power · {p['max_watts']} W limit · SWR ≤ {p['swr_hundredths'] / 100:g}\n"
            f"Raw trips above {p['max_forward_code']} forward / {p['max_swr_code']} SWR\n"
            f"RX ≤ {p['release_ms']} ms · expires {time.strftime('%H:%M:%S', time.gmtime(p['until_s']))} UTC"
        )

    return (
        f"{p['frame_id']} · 7.098500 MHz USB\n"
        f"Minimum RF setting · {p['max_watts']} W ceiling\n"
        f"SWR ≤ {p['swr_hundredths'] / 100:g} · RX ≤ {p['release_ms']} ms\n"
        f"Analyzer {p['analyzer_floor']} · {time.strftime('%H:%M:%S', time.gmtime(p['until_s']))} UTC expiry"
    )


class Operator:
    """Only read from a private inherited socket. Network failure cannot block CAT."""

    def __init__(self, sock):
        self.sock, self.last, self.client = sock, None, None

    def check(self):
        while select.select([self.sock], [], [], 0)[0]:
            packet = self.sock.recv(128)
            require(packet, "operator disconnected")
            stamp = float(packet)
            require(
                0 <= time.monotonic() - stamp < GAP
                and (self.last is None or 0 < stamp - self.last < GAP),
                "stale hold",
            )
            self.last = stamp
        require(self.last is not None and time.monotonic() - self.last < GAP, "hold expired")

    def start_client(self, session):
        self.check()
        p = session.p
        require(self.client is None, "already started")
        trusted(CLIENT)
        self.client = subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-E",
                "-s",
                str(CLIENT),
                "--one-burst",
                p["frame_id"],
                "--purpose",
                p["purpose"],
                "--sha256",
                p["sha256"],
                *(["--dial-hz", str(p["dial_hz"])] if p["purpose"] == CHECK else []),
            ],
            env={},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
        )

    def finish(self):
        if self.client is not None:
            try:
                self.client.wait(3)
            except subprocess.TimeoutExpired:
                self.client.terminate()
                raise


def report(sock, **data):
    sock.sendall(json.dumps(data, allow_nan=False).encode())


def review(sock, journal, radio, identity, *, reception=False):
    record = json.loads(journal.latch.read_text())
    p = record["profile"]
    require((p["purpose"] == CHECK) == reception, "wrong review mode")
    authorize(p, p["purpose"])
    require(p["device_sha256"] == identity, "recovery device")
    sid = record["session"]
    confirm_recovery_rx(radio)
    eligible = journal.completed(sid)
    detail = p["frame_id"] + " · " + p["purpose"]
    silent = p["purpose"] == "dummy-silent"
    if eligible:
        events = json.loads((journal.root / ("result-" + sid)).read_text())["events"]
        elapsed = [ev["elapsed_ms"] for ev in events if ev["event"] == "rx_check_complete"]
        require(len(elapsed) == 1 and elapsed[0] <= p["release_ms"], "release timing")
        detail += f"\nThree RX replies in {elapsed[0]:.1f} ms"
        meters = {
            field: [int(e["raw"]) for e in events if e["event"] == "poll" and e["field"] == field]
            for field in ("forward", "swr")
        }
        if not all(meters.values()):
            eligible = False
            detail += "\nMissing meter samples. Cannot qualify."
        else:
            fwd = max(meters["forward"])
            swr = max(meters["swr"])
            detail += f"\nRaw peaks · forward {fwd} · SWR {swr}"
            if (fwd == 0) != silent:
                eligible = False
                detail += "\nUnexpected meter response. Cannot qualify."
    else:
        detail += "\nInterrupted or failed. Cannot qualify."
        previous = journal.root / ("result-" + sid)
        if previous.exists():
            result = json.loads(previous.read_text())
            detail += "\n" + (result["status"]["fault"] or "No clean completion")[:120]
            for ev in result["events"]:
                if ev["event"] == "rx_check_complete":
                    detail += f"\nRX check {ev['elapsed_ms']:.1f} ms"
    if reception:
        require(radio.read("forward") == "0000", "check RF locally")
        eligible = False
        detail += "\nUnscored · check panel RX and audio stopped."
    report(
        sock,
        phase="review",
        eligible=eligible,
        trace=""
        if reception
        else (
            "Analyzer remained quiet while keyed."
            if silent
            else "Analyzer showed RF during the frame and a return to quiet."
        ),
        detail=detail if reception else detail + "\nAnalyzer threshold " + p["analyzer_floor"],
    )
    deadline = time.monotonic() + 100
    while time.monotonic() < deadline:
        require(
            select.select([sock], [], [], max(0, deadline - time.monotonic()))[0],
            "review timeout",
        )
        packet = sock.recv(1024)
        require(packet, "lost review")
        if not packet.startswith(b"{"):
            continue  # pending heartbeats carry no approvals
        msg = json.loads(packet)
        require(
            msg["op"] == "review" and msg["quiet"] is True and type(msg["accept"]) is bool,
            "review refused",
        )
        observations = dict(
            operator_panel_rx=True,
            operator_rf_quiet=None if reception else True,
            rf_verified=False,
            session=sid,
            accepted=False,
            interface="phone",
        )
        if reception:
            require(not msg["accept"] and msg.get("readings") == [], "check cannot qualify")
            observations["operator_audio_stopped"] = True
            require(radio.read("forward") == "0000", "check RF locally")
        if msg["accept"]:
            vals = msg["readings"]
            require(
                eligible
                and msg.get("observed") is True
                and isinstance(vals, list)
                and len(vals) == 3
                and all(type(v) in (int, float) for v in vals),
                "review denied",
            )
            observations.update(
                readings(p, *vals),
                operator_analyzer_response="silent" if silent else "frame",
            )
        require(not radio.asserted(), "RX changed")
        journal.recover(sid, observations)
        report(sock, phase="done", accepted=observations["accepted"])
        return
    raise TimeoutError("expired review")


def wait_window(sock, p):
    # The operator can pair early. Never move the approved interval or start
    # a hold countdown before it opens. An early disconnect cancels the wait.
    delay = p["from_s"] - time.time()
    require(delay <= 30, "window too far ahead")
    if delay > 0:
        require(not select.select([sock], [], [], delay)[0], "cancelled before window")
    require(p["from_s"] <= time.time() < p["until_s"] - 10, "window")


def worker(sock, action):
    """The process owning the radio has no network listener."""
    os.umask(0o077)
    with sock:
        j = Journal(ROOT)
        with connection() as (radio, _, identity):
            if action in ("review", "check-review"):
                return review(sock, j, radio, identity, reception=action == "check-review")
            p, pcm = prepare(j, radio, identity)
            authorize(p, action)
            wait_window(sock, p)
            report(sock, phase="ready", purpose=action, detail=summary(p))
            op = Operator(sock)
            require(
                select.select([sock], [], [], max(0, p["until_s"] - time.time() - 8))[0],
                "arm expired",
            )
            op.check()
            try:
                session = run_armed(j, radio, p, pcm, operator=op)
            finally:
                op.finish()
            require(
                session is not None
                and session.released
                and (op.client.returncode == 0 or session.phase == "faulted"),
                "check RX and review lockout",
            )
            review(sock, j, radio, identity, reception=action == CHECK)


async def read_worker(sock, limit):
    raw = await asyncio.wait_for(asyncio.get_running_loop().sock_recv(sock, 4096), limit)
    require(raw, "supervisor stopped")
    return json.loads(raw)


async def operate(ws, action):
    reception = action in (CHECK, "check-review")
    mode = "ON AIR · UNSCORED" if reception else LIVE
    channel, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    channel.setblocking(False)
    proc = multiprocessing.get_context("spawn").Process(target=worker, args=(child, action))
    proc.start()
    child.close()
    try:
        await send(
            ws,
            "waiting",
            mode,
            "Checking station",
            "Do not press PTT. Keep the manual stop ready.",
        )
        info = await read_worker(channel, 40)
        if action not in ("review", "check-review"):
            require(
                info["phase"] == "ready" and info["purpose"] == action,
                "unexpected stage",
            )
            label = (
                "Silent PTT · no playback"
                if action == "dummy-silent"
                else "Transmit one 5.376 s frame"
            )
            await send(
                ws,
                "hold",
                mode,
                label,
                info["detail"] + "\nHold until the RX review appears.",
            )
            hold = Hold()
            while True:
                armed, stamp = await beat(ws, hold)
                if select.select([channel], [], [], 0)[0]:
                    info = await read_worker(channel, 1)
                    break
                if armed:
                    channel.send(repr(stamp).encode())
        require(info["phase"] == "review", "missing result")
        await send(
            ws,
            "review",
            mode,
            "Let go · verify release",
            info["detail"],
            eligible=info["eligible"],
            trace=info["trace"],
        )
        msg = await receive(ws, 90)
        require(msg.get("op") == "review", "review required")
        report(channel, **msg)
        result = await read_worker(channel, 3)
        require(result["phase"] == "done", "no completion")
        await send(
            ws,
            "end",
            mode,
            "Check closed · unscored"
            if reception
            else ("Result recorded" if result["accepted"] else "Stage unqualified"),
            "Session closed. No automatic rearm.",
        )
    finally:
        channel.close()  # guaranteed EOF, including cancellation and network exceptions
        await asyncio.get_running_loop().run_in_executor(None, proc.join, 5)
        if proc.is_alive():
            print(
                "Supervisor still alive. Check manual power stop immediately.",
                flush=True,
            )
