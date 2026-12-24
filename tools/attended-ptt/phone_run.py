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

from fragments import LAYOUTS
from ic7200 import connection, require
from phone import GAP, Hold, LIVE, beat, receive, send
from telemetry import collect_rx
from station import (CHECK, CHECK_ALC_STOP, SWEEP, ONE, ZERO, FIVE, PAIR, DIAGNOSTICS, PROBES, MUTED,
                     ON_DEMAND, PROFILE, Journal, ROOT, trusted, validate)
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
    if action in (CHECK, *DIAGNOSTICS):
        require(p["purpose"] == action, "wrong diagnostic profile")
        validate(p)
    else:
        bench(p, action)


def summary(p):
    if p["purpose"] in PROBES:
        setting = "hardware muted" if p["purpose"] == MUTED else "unmuted"
        return (
            "7.098500 MHz USB · LOW · dummy load only\n"
            f"PTT up to 300 ms · playback disabled · mixer −10 dB · {setting}\n"
            "Stop above ALC 9, forward 1 or SWR code " + str(p["max_swr_code"])
        )
    if p["purpose"] in PAIR:
        return (
            "7.098500 MHz USB · LOW · USB 239 · −10 dB\n"
            "Keys PTT for a 1 s observation (1.2 s software limit). "
            "Allow ALC 1 once after ALSA accepts samples. Stop on early, higher or repeat ALC, "
            f"forward above 1 or SWR above {p['max_swr_code']}. Watts unverified."
        )
    if p["purpose"] == ONE:
        return (
            "7.098500 MHz USB · LOW · 5% · mixer −10 dB · USB 239\n"
            "Allow ALC 1 once after ALSA accepts audio. Stop on early, higher or repeat ALC, "
            f"forward above 1 or SWR above {p['max_swr_code']}. Watts unverified."
        )
    if p["purpose"] == SWEEP:
        return (
            f"{p['frame_id']} · 7.098500 MHz USB · LOW · dummy load only\n"
            f"Audio {p['gain_permille'] / 10:g}% · mixer −10 dB · USB 239\n"
            "Stop at forward above 1 or any ALC. Watts unverified."
        )
    if p["purpose"] == CHECK:
        if p.get("power_basis") == "setting-only":
            setting = f"Nominal {p['nominal_percent']}% RF · watts unmeasured · −20 dB mixer"
        else:
            setting = "Minimum power" if p["power_code"] == 0 else "Nominal 25% · watts unverified"
            setting += f" · {p['max_watts']} W limit"
        label = p["frame_id"]
        if "payload_text" in p:
            label += " · Payload " + p["payload_text"]
        if "fragment_mode" in p:
            mode, index = p["fragment_mode"], p["fragment_index"]
            layout = LAYOUTS[mode]
            kind = "data" if index < layout.count else "repair"
            label += (f" · {mode} {p['transfer_sha256'][:12]} · {kind} slot {index} "
                      f"(0–{layout.total - 1}) · one 5.376 s playback\n")
        end = (
            "No start countdown"
            if p.get("start") == ON_DEMAND
            else "expires " + time.strftime("%H:%M:%S", time.gmtime(p["until_s"])) + " UTC"
        )
        return (
            f"{label} · {p['dial_hz'] / 1e6:.6f} MHz USB · "
            f"{(p['dial_hz'] + 1500) / 1e6:.6f} MHz center\n"
            f"{setting} · SWR ≤ {p['swr_hundredths'] / 100:g}\n"
            f"Audio {p['gain_permille'] / 10:g}% · USB level {p['usb_gain']}\n"
            f"Stop at panel ALC limit. Backup trip at raw {CHECK_ALC_STOP}.\n"
            f"Raw trips above {p['max_forward_code']} forward / {p['max_swr_code']} SWR\n"
            f"RX ≤ {p['release_ms']} ms · {end}"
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


def review(sock, journal, radio, identity, *, reception=False, sweep=False):
    record = json.loads(journal.latch.read_text())
    p = record["profile"]
    require((p["purpose"] == CHECK) == reception and (p["purpose"] in DIAGNOSTICS) == sweep,
            "wrong review mode")
    unscored = reception or sweep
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
        if p["purpose"] in PAIR:
            detail += "\nObservation ended · partial playback by design"
        detail += f"\nThree RX replies in {elapsed[0]:.1f} ms"
        meters = {
            field: [int(e["raw"]) for e in events if e["event"] == "poll" and e["field"] == field]
            for field in ("forward", "swr", "alc")
        }
        if not all(meters.values()):
            eligible = False
            detail += "\nMissing meter samples. Cannot qualify."
        else:
            fwd = max(meters["forward"])
            swr = max(meters["swr"])
            detail += f"\nRaw peaks · forward {fwd} · SWR {swr} · ALC {max(meters['alc'])}"
            if not sweep and (fwd == 0) != silent:
                eligible = False
                detail += "\nUnexpected meter response. Cannot qualify."
    else:
        detail += "\nInterrupted or failed. Cannot qualify."
        previous = journal.root / ("result-" + sid)
        if previous.exists():
            result = json.loads(previous.read_text())
            detail += "\n" + (result["status"]["fault"] or "No clean completion")[:120]
            if sweep:
                for name, meter in result["status"]["meters"].items():
                    detail += f"\n{name} peak " + (str(meter["peak"]) if meter else "unknown")
            for ev in result["events"]:
                if ev["event"] == "rx_check_complete":
                    detail += f"\nRX check {ev['elapsed_ms']:.1f} ms"
    if unscored:
        require(radio.read("forward") == "0000", "check RF locally")
        eligible = False
        detail += "\nUnscored · check panel RX and audio stopped."
    report(
        sock,
        phase="review",
        eligible=eligible,
        trace=""
        if unscored
        else (
            "Analyzer remained quiet while keyed."
            if silent
            else "Analyzer showed RF during the frame and a return to quiet."
        ),
        detail=detail if unscored else detail + "\nAnalyzer threshold " + p["analyzer_floor"],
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
            operator_rf_quiet=None if unscored else True,
            rf_verified=False,
            session=sid,
            accepted=False,
            interface="phone",
        )
        if unscored:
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


def live_capture(p, root):
    state = json.loads((root / ("live-" + p["frame_id"])).read_text())
    require(
        state["dial_hz"] == p["dial_hz"]
        and state["approval"] == p["approval"]
        and 0 <= time.monotonic() - state["stamp"] < 3,
        "receiver unavailable",
    )


def start_on_hold(p, root):
    validate(p)
    require(p.get("start") == ON_DEMAND, "operator start not approved")
    if p["purpose"] not in DIAGNOSTICS:
        live_capture(p, root)
    now = int(time.time())
    bounded = dict(p, from_s=now, until_s=now + 30)
    del bounded["start"]
    validate(bounded)
    return bounded


async def prepare_receiver(ws, p, root):
    require(p.get("start") == ON_DEMAND, "expected operator start")
    validate(p)
    await send(
        ws,
        "standby",
        "RX ONLY",
        "Paired · take your time",
        summary(p)
        + "\nTap Prepare when ready. Keep this page open. Wait for live recording before holding.",
    )
    require(await receive(ws, None) == {"op": "prepare"}, "preparation cancelled")
    request = root / ("listen-" + p["frame_id"])
    with request.open("x") as f:
        json.dump(dict(approval=p["approval"], dial_hz=p["dial_hz"]), f)
    print("Receiver requested", flush=True)
    deadline = time.monotonic() + 100
    while time.monotonic() < deadline:
        if (root / ("live-" + p["frame_id"])).exists():
            live_capture(p, root)
            return
        require(not (root / ("failed-" + p["frame_id"])).exists(), "receiver preflight failed")
        await send(
            ws,
            "waiting",
            "RX ONLY",
            "Preparing receiver",
            "Checking UCSD audio and the local channel. Stay on this page. No RF.",
        )
        await asyncio.sleep(1.5)
    raise TimeoutError("no receiver")


def worker(sock, action):
    """The process owning the radio has no network listener."""
    os.umask(0o077)
    with sock:
        j = Journal(ROOT)
        with connection() as (radio, codec, identity):
            if action in ("review", "check-review", "sweep-review"):
                return review(sock, j, radio, identity, reception=action == "check-review",
                              sweep=action == "sweep-review")
            p, pcm = prepare(j, radio, identity)
            manual = action in (ON_DEMAND, *DIAGNOSTICS)
            authorize(p, CHECK if action == ON_DEMAND else action)
            require(manual or action != CHECK or p["power_code"] == 0, "operator start required")
            require((p.get("start") == ON_DEMAND) == manual, "wrong start mode")
            if action == ON_DEMAND:
                live_capture(p, ROOT)
            elif not manual:
                wait_window(sock, p)
            if manual:
                radio.receiver_samples = collect_rx(radio)
            report(sock, phase="ready", purpose=action, detail=summary(p))
            op = Operator(sock)
            require(
                select.select(
                    [sock], [], [], None if manual else max(0, p["until_s"] - time.time() - 8)
                )[0],
                "arm expired",
            )
            op.check()
            if manual:
                p = start_on_hold(p, ROOT)
            try:
                session = run_armed(j, radio, p, pcm, operator=op, codec=codec)
            finally:
                op.finish()
            require(
                session is not None
                and session.released
                and (op.client.returncode == 0 or session.phase == "faulted"),
                "check RX and review lockout",
            )
            review(sock, j, radio, identity, reception=action in (CHECK, ON_DEMAND),
                   sweep=action in DIAGNOSTICS)


async def read_worker(sock, limit):
    raw = await asyncio.wait_for(asyncio.get_running_loop().sock_recv(sock, 4096), limit)
    require(raw, "supervisor stopped")
    return json.loads(raw)


async def wait_for_press(ws, p, root):
    # No hold deadline or queued challenges while reading the page.
    while True:
        live_capture(p, root)
        try:
            msg = await receive(ws, 1)
        except asyncio.TimeoutError:
            continue
        require(msg == {"op": "press"}, "press required")
        live_capture(p, root)
        return


async def operate(ws, action):
    manual = action == ON_DEMAND
    reception = action in (CHECK, "check-review", ON_DEMAND)
    sweep = action in (*DIAGNOSTICS, "sweep-review")
    if manual:
        trusted(PROFILE)
        request = json.loads(PROFILE.read_text())
        validate(request)
        require(request.get("start") == ON_DEMAND, "wrong mode")
        if (ROOT / ("live-" + request["frame_id"])).exists():
            live_capture(request, ROOT)
        else:
            await prepare_receiver(ws, request, ROOT)
    mode = "DUMMY LOAD · SWEEP" if sweep else "ON AIR · UNSCORED" if reception else LIVE
    if action in PROBES:
        mode = "DUMMY LOAD · SILENT ALC"
    elif action in PAIR:
        mode = "DUMMY LOAD · MATCHED PAIR"
    elif action == ONE:
        mode = "DUMMY LOAD · ONE COUNT"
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
        if action not in ("review", "check-review", "sweep-review"):
            require(
                info["phase"] == "ready" and info["purpose"] == action,
                "unexpected stage",
            )
            label = (
                "A · keyed digital silence" if action == ZERO else
                "B · 5% audio" if action == FIVE else
                "5% · single ALC count" if action == ONE else
                "Muted silent ALC check" if action == MUTED else
                "Silent ALC check" if action in PROBES else
                "One gain step" if sweep else "UCSD recording · one frame"
                if manual
                else "Silent PTT · no playback"
                if action == "dummy-silent"
                else "Transmit one 5.376 s frame"
            )
            await send(
                ws,
                "hold",
                mode,
                label,
                info["detail"] + "\nHold until the RX review appears.",
                onDemand=manual or sweep,
            )
            if manual:
                await wait_for_press(ws, request, ROOT)
            if sweep:
                require(json.loads(await ws.recv()) == {"op": "press"}, "press required")
            hold = Hold()
            while True:
                armed, stamp = await beat(ws, hold)
                if select.select([channel], [], [], 0)[0]:
                    info = await read_worker(channel, 1)
                    break
                if manual:
                    live_capture(request, ROOT)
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
            if reception or sweep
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
