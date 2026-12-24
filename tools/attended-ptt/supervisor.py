"""Attended one-shot IC-7200 supervisor. See README.md before any hardware use."""

import argparse
import itertools
import json
import os
import secrets
import select
import signal
import socket
import sys
import struct
import time

from telemetry import snapshot
from ic7200 import bcd, connection, require
from station import (
    Audio,
    CHECK,
    CHECK_ALC_STOP,
    ON_DEMAND,
    requires_baseline_mixer,
    SWEEP,
    ONE,
    PAIR,
    FIVE,
    ZERO,
    DIAGNOSTICS,
    MUTED,
    PROBES,
    sweep_mixer,
    approved_dial,
    Journal,
    MODEM,
    PROFILE,
    ROOT,
    WAV,
    expected,
    trusted,
    utc,
    validate,
    verify,
    waveform,
)

HEARTBEAT = 0.50


class Session:
    def __init__(self, radio, audio, journal, profile):
        self.radio, self.journal, self.p = radio, journal, profile
        self.sid = secrets.token_hex(16)
        self.phase = "armed"
        self.permit = self.nonce = self.released = self.fault = None
        self.playing = self.audio_complete = self.active = self.stopping = False
        self.events = []
        self.expiry = time.monotonic() + profile["until_s"] - time.time()
        self.alc_one_used = False
        self.probe = profile["purpose"] in PROBES
        self.silent = self.probe or profile["purpose"] == "dummy-silent"
        self.matched = profile["purpose"] in PAIR
        self.limit = 1.2 if self.matched else 0.30 if self.silent else 6.2
        self.config = expected(profile)
        self.meters = dict(forward=None, swr=None, alc=None)
        # Keep PTT, forward and SWR at least once every five queries.
        # A gain step may end at the first forward response. Read ALC first.
        extras = ["frequency", "power", "mode", "vox", "data", "normal_input",
                  "usb_gain", "dial_lock"]
        if profile["purpose"] in (CHECK, *DIAGNOSTICS):
            extras.append("tuner")
        order = ("ptt", "forward", "swr", "alc")
        if profile["purpose"] in (SWEEP, ONE, *PAIR):
            order = ("ptt", "alc", "forward", "swr")
        self.checks = itertools.cycle(field for config in extras for field in (*order, config))
        if profile["purpose"] in (CHECK, *DIAGNOSTICS):
            self.config["tuner"] = "01" if profile["purpose"] == CHECK else "00"
        if self.probe:
            # Keep all meter and PTT checks in each five-query cycle.
            self.checks = itertools.cycle(("ptt", "alc", "forward", "swr", "alc"))
        self.cancel_pending = lambda: False
        self.operator_check = None
        self.mixer_check = None
        self.event("armed", utc=utc())
        self.events.extend(getattr(radio, "receiver_samples", []))
        self.attach_audio(audio)

    def attach_audio(self, audio):
        require(not self.active and not self.playing and not getattr(self, "audio", None),
                "player already reserved")
        self.audio = audio
        if hasattr(audio, "pcm"):
            self.events.append(dict(event="pcm", monotonic_ns=audio.calculated_ns, **audio.pcm))
        self.last_frames = 0

    def config_read(self, field, raw):
        self.event("config", field=field, raw=raw)

    def mixer_read(self, enabled, channels):
        self.event("mixer", left_db=channels[0]-128, right_db=channels[1]-128,
                   left_muted=not enabled, right_muted=not enabled)
        if requires_baseline_mixer(self.p):
            require(enabled == 1 and channels == (108, 108), "reception mixer changed")
        if self.p["purpose"] == MUTED:
            require(enabled == 0 and channels == (118, 118), "hardware mute not verified")

    def capture_progress(self):
        frames = getattr(self.audio, "progress", 0)
        if frames > self.last_frames:
            if not self.last_frames:
                self.events.append(dict(event="alsa_first", monotonic_ns=self.audio.first_ns))
            self.events.append(dict(event="alsa_progress", monotonic_ns=self.audio.progress_ns,
                                    frames=frames))
            self.last_frames = frames

    def telemetry(self, kind):
        return snapshot(kind, self.sid, self.p, self.events)

    def event(self, action, **extra):
        self.events.append(dict(event=action, monotonic_ns=time.monotonic_ns(), **extra))

    def window(self, margin=0):
        return (
            not self.stopping
            and self.p["from_s"] <= time.time() < self.p["until_s"] - margin
            and time.monotonic() + margin < self.expiry
        )

    def status(self):
        return dict(
            session_id=self.sid,
            phase=self.phase,
            state_revision=1,
            frame_id=self.p["frame_id"],
            sha256=self.p["sha256"],
            purpose=self.p["purpose"],
            heartbeat_nonce=self.nonce,
            remaining_ms=max(0, int(1000 * (self.expiry - time.monotonic()))),
            ptt_released=self.released,
            audio_complete=self.audio_complete,
            meters=self.meters.copy(),
            fault=self.fault,
            rf_verified=False,
        )

    def observation(self, up):
        return dict(
            requested_action="key_up" if up else "key_down",
            observed_ptt_asserted=True if up else (False if self.released else None),
            release_confirmed=self.released is True,
            observed_at_utc=utc(),
        )

    def check_rx(self, start):
        for i in range(3):
            if i:
                time.sleep(0.025)
            require(not self.radio.asserted(), "radio still keyed")
            self.event("rx", sample=i + 1)
        elapsed = (time.monotonic() - start) * 1000
        self.event("rx_check_complete", elapsed_ms=round(elapsed, 3))
        require(elapsed <= self.p["release_ms"], "late RX")

    def stop(self, reason=None):
        # Never wait on storage, logging, a player join or a permit to release.
        prior = self.phase in ("closed", "faulted")
        self.phase, self.fault = "closed", self.fault if prior else reason
        self.nonce = self.permit = None
        self.released = False
        start = time.monotonic()
        self.event("release_requested")
        try:
            if self.audio:
                self.audio.abort()
        except Exception as e:
            self.fault = "player stop: " + str(e)
        finally:
            try:
                self.radio.drive(False)
                self.check_rx(start)
                self.released = True
            except Exception as e:
                self.fault = "release unconfirmed: " + str(e)
        self.active = False
        if not self.released:
            print(
                "PTT RELEASE UNKNOWN. USE LOCAL POWER STOP NOW.",
                file=sys.stderr,
                flush=True,
            )
        if self.audio and not self.audio.closed():
            self.fault = (
                "audio closure unknown"
                if not self.fault
                else self.fault + "; audio closure unknown"
            )
        if hasattr(self.audio, "underruns"):
            self.capture_progress()
            self.event("alsa_exit", underruns=self.audio.underruns)
            if self.matched and self.audio.underruns and not self.fault:
                self.fault = "ALSA underrun"
        if self.fault:
            self.phase = "faulted"
        self.event("released" if self.released else "unknown")
        try:
            name = "repeat-stop-" + secrets.token_hex(8) if prior else "result-" + self.sid
            self.journal.save(name, dict(status=self.status(), events=self.events,
                                        telemetry={k: self.telemetry(k) for k in ("tx", "rx", "audio")}))
        except Exception:
            self.phase, self.fault = "faulted", "result journal failure"
        return self.observation(False)

    def finish(self):
        # Never qualify an earlier clean result if a subsequent release failed
        # or the supervisor exited before finishing the connection.
        if self.phase == "closed" and self.released is True and not self.fault:
            self.journal.save("complete-" + self.sid, dict(status=self.status()))

    def tick(self):
        if self.phase in ("closed", "faulted"):
            return
        now = time.monotonic()
        if not self.window():
            self.stop("local stop or expired authorization")
        elif self.phase == "permitted" and now >= self.permit_end:
            self.stop("permit expired")
        elif self.active:
            if now >= self.deadline - 0.10:  # reserve one bounded CI-V transaction
                self.stop(None if self.silent and now <= self.deadline else "hard deadline")
                return
            if self.audio and not self.playing:
                require(self.audio.child.poll() is None, "codec reservation lost")
            if now >= self.pulse_end:
                self.stop("heartbeat lost")
                return
            if not self.silent and not self.playing and now >= self.play_at:
                self.event("play")
                self.audio.start()
                self.playing = True
            finished = self.playing and self.audio.complete()
            if self.playing:
                self.capture_progress()
            if self.matched:
                if finished:
                    self.stop("early matched drain")
                    return
                # Bound both observations relative to the TX reply. The earlier
                # assertion deadline, heartbeat and stop checks always win.
                if time.monotonic_ns() - self.tx_ns >= 1_000_000_000:
                    if (not self.playing or self.last_frames < 36000
                            or any(not m or m["samples"] < 2 for m in self.meters.values())):
                        self.stop("incomplete matched observation")
                    else:
                        self.event("matched_window", frames=self.last_frames)
                        self.stop()
                    return
            if finished:
                self.audio_complete = True
                self.event("drained")
                self.stop()
                return
            if now >= self.poll_at:
                field = next(self.checks)
                if field == "ptt" and self.mixer_check:
                    self.mixer_check(self.mixer_read)
                value = self.radio.read(field)
                self.event("poll", field=field, raw=value)
                code = None
                if field in self.meters:
                    code = bcd(value)
                    prior = self.meters[field]
                    self.meters[field] = dict(
                        latest=code,
                        peak=max(code, prior["peak"]) if prior else code,
                        samples=prior["samples"] + 1 if prior else 1,
                        elapsed_ms=(self.events[-1]["monotonic_ns"] - self.tx_ns) // 1_000_000,
                    )
                if field in ("forward", "swr"):
                    if field == "forward" and self.silent and not self.probe:
                        require(code == 0, "unexpected forward power during silent trial")
                    require(code <= self.p["max_" + field + "_code"], field + " trip")
                elif field != "alc":
                    require(
                        value == ("01" if field == "ptt" else self.config[field]),
                        "changed " + field,
                    )
                if self.p["purpose"] == CHECK and field == "alc" and code >= CHECK_ALC_STOP:
                    self.stop("reception ALC trip")
                    return
                if self.probe and field == "alc" and code > 9:
                    self.stop("silent ALC trip")
                    return
                if self.p["purpose"] in (SWEEP, ONE, *PAIR):
                    # A play request alone does not establish ALSA acceptance.
                    # Zero samples never replenish this session's allowance.
                    if (self.p["purpose"] in (ONE, *PAIR) and field == "alc" and code == 1
                            and self.playing and self.last_frames > 0 and not self.alc_one_used):
                        self.alc_one_used = True
                        self.event("alc_one_used", code=code, frames=self.last_frames)
                    elif (field == "forward" and code > 1) or (field == "alc" and code > 0):
                        self.stop("sweep endpoint " + field)
                        return
                self.poll_at = now + 0.025

    def command(self, m):
        op = m["op"]
        if op == "stop":
            return self.stop("operator stop")
        if op == "telemetry":
            return self.telemetry(m["kind"])
        if op == "status":
            return self.status()
        if op == "ptt":
            return self.radio.asserted()
        if op == "state":
            require(not self.active, "use session while active")
            verify(self.radio, self.p, self.operator_check, self.config_read)
            return dict(
                radio_info="IC-7200",
                frequency_hz=approved_dial(self.p["purpose"], self.p.get("dial_hz")),
                mode="USB",
                passband_hz=None,
                ptt_asserted=False,
                rf_power_fraction=None,
                observed_at_utc=utc(),
                state_revision=1,
                field_errors={
                    "rf_power_fraction": "raw code only",
                    "passband_hz": "filter 2",
                },
            )
        require(m.get("session") == self.sid, "session mismatch")
        if op == "heartbeat" and self.phase in ("closed", "faulted"):
            return self.status()
        if op == "heartbeat":
            require(
                self.active
                and self.nonce
                and m.get("nonce") == self.nonce
                and time.monotonic() < self.pulse_end,
                "invalid heartbeat",
            )
            self.nonce = secrets.token_hex(16)
            self.pulse_end = time.monotonic() + HEARTBEAT
            return self.status()
        require(self.window(self.limit + 1), "insufficient window")
        if op == "permit":
            require(self.phase == "armed" and m["revision"] == 1, "permit refused")
            verify(self.radio, self.p, self.operator_check, self.config_read)
            self.journal.consume(self.sid, self.p)
            require(self.window(self.limit + 1), "expired during journal write")
            self.phase = "permitted"
            self.permit = secrets.token_hex(24)
            self.permit_end = time.monotonic() + 5
            self.event("permit")
            return dict(
                session_id=self.sid,
                transmit_permit_id=self.permit,
                valid_for_ms=5000,
                max_key_up_ms=round(1000 * self.limit),
            )
        require(
            op == "start"
            and self.phase == "permitted"
            and self.permit
            and self.permit == m["permit"],
            "no current permit",
        )
        self.permit = None
        verify(self.radio, self.p, self.operator_check, self.config_read)
        if self.audio:
            require(self.audio.child.poll() is None, "player gone")
        require(
            self.window(self.limit + 1) and time.monotonic() < self.permit_end,
            "expired or stopped before assertion",
        )
        baseline = requires_baseline_mixer(self.p)
        if self.p["purpose"] in DIAGNOSTICS or baseline:
            require(self.mixer_check is not None, "sweep mixer unavailable")
            self.mixer_check(self.mixer_read)
            self.event("mixer_checked", mixer_db=-20 if baseline else -10,
                       requested_mute=self.p["purpose"] == MUTED,
                       gain_permille=self.p["gain_permille"])
        require(not self.cancel_pending(), "stop, disconnect or concurrent input before key")
        self.active = True  # includes an ambiguous write or lost acknowledgment
        self.phase = "keyed"
        self.deadline = time.monotonic() + self.limit
        self.event("assert_request")
        self.radio.drive(True)
        require(self.radio.asserted(), "TX unconfirmed")
        self.event("tx")
        self.tx_ns = self.events[-1]["monotonic_ns"]
        self.poll_at = time.monotonic()
        self.play_at = time.monotonic() + self.p["lead_ms"] / 1000
        self.pulse_end = time.monotonic() + HEARTBEAT
        self.nonce = secrets.token_hex(16)
        return self.observation(True)


def serve(sock, session, console=None, operator=None):
    """Single owner, bounded messages, no blocking writes while keyed."""
    sock.setblocking(False)
    buf = b""
    last = time.monotonic()
    readers = [sock] if console is None else [sock, console]

    def cancelled():
        if operator is not None:
            operator.check()
        return bool(select.select(readers, [], [], 0)[0])

    session.cancel_pending = cancelled
    session.operator_check = operator.check if operator is not None else None
    try:
        while not session.stopping:
            if operator is not None and session.phase not in ("closed", "faulted"):
                operator.check()
            try:
                session.tick()
            except ValueError as exc:
                if operator is None or not session.active:
                    raise
                # Release before returning the trip to the MCP monitor.
                # Keep the phone connected for a non-qualifying review.
                session.stop(str(exc))
            if session.phase in ("closed", "faulted") and time.monotonic() - last > 10:
                break
            ready = select.select(readers, [], [], 0.005)[0]
            if console is not None and console in ready:
                break
            if sock not in ready:
                continue
            chunk = sock.recv(2048)
            if not chunk:
                break
            buf += chunk
            require(len(buf) <= 2048, "oversized request")
            if b"\n" not in buf:
                continue
            line, buf = buf.split(b"\n", 1)
            require(not buf, "pipelined commands")
            last = time.monotonic()
            try:
                result = {"data": session.command(json.loads(line))}
            except Exception as e:
                if session.phase not in ("faulted", "closed"):
                    session.stop(str(e))
                result = {"error": str(e)}
            sock.sendall(json.dumps(result).encode() + b"\n")
    except Exception as e:
        if session.active:
            session.stop(str(e))
        raise
    finally:
        if session.phase not in ("faulted", "closed") or session.active:
            session.stop("disconnect or local stop")
    session.finish()


def readings(p, forward, reflected, swr):
    require(p["purpose"] not in (CHECK, *DIAGNOSTICS), "unscored check")
    require(0 <= reflected <= forward <= p["max_watts"], "wattmeter range")
    if p["purpose"] == "dummy-silent":
        require(forward == reflected == swr == 0, "unexpected silent RF")
    else:
        require(
            forward > 0 and 1 <= swr <= p["swr_hundredths"] / 100,
            "RF absent or excessive SWR",
        )
    return dict(accepted=True, forward_w=forward, reflected_w=reflected, swr=swr)


def confirm_recovery_rx(radio):
    radio.drive(False)
    for _ in range(3):
        time.sleep(0.05)
        require(not radio.asserted(), "PTT release unknown, use local power stop")


def local_review(journal, radio, identity):
    record = json.loads(journal.latch.read_text())
    require(record["profile"]["device_sha256"] == identity, "wrong recovery device")
    session = record["session"]
    require(record["profile"]["purpose"] not in (CHECK, *DIAGNOSTICS), "use phone check-review")
    print("Review interrupted or spent session", session, flush=True)
    # Recovery never asserts PTT. Require new readings even for a recorded success.
    confirm_recovery_rx(radio)
    require(
        input(
            "Panel RX, analyzer quiet, audio stopped, incident reviewed. Type REVIEW "
            + session
            + " to acknowledge: "
        )
        == "REVIEW " + session,
        "review declined",
    )
    observations = dict(
        operator_panel_rx=True,
        operator_rf_quiet=True,
        rf_verified=False,
        session=session,
        accepted=False,
    )
    if journal.completed(session):
        if (
            input("Accept observed conducted results for review? Type ACCEPT or press Enter: ")
            == "ACCEPT"
        ):
            p = record["profile"]
            forward = float(input("Peak forward W: "))
            reflected = float(input("Peak reflected W: "))
            swr = float(input("Maximum SWR ratio (0 if no measurable output): "))
            observations.update(readings(p, forward, reflected, swr))
    require(not radio.asserted(), "RX changed")
    journal.recover(session, observations)


def prepare(journal, radio, identity):
    require(not journal.latch.exists(), "pending local recovery")
    trusted(PROFILE)
    p = json.loads(PROFILE.read_text())
    validate(p)
    # A hold creates a bounded copy later. Never accept a scheduled input file here.
    if requires_baseline_mixer(p):
        require(p.get("start") == ON_DEMAND, "higher drive requires operator start")
    journal.check_prior(p)
    require(identity == p["device_sha256"], "device mismatch")
    require(not (ROOT / ("spent-" + p["frame_id"])).exists(), "spent ID")
    trusted(MODEM)
    trusted(WAV)
    pcm = waveform(p, WAV.read_bytes(), MODEM)
    verify(radio, p)
    return p, pcm


def run_armed(journal, radio, p, pcm, *, console=None, operator=None, codec=None):
    require(p["from_s"] <= time.time() < p["until_s"] - 8, "outside window")
    require((console is None) != (operator is None), "one operator required")
    if p["purpose"] in (CHECK, *DIAGNOSTICS):
        validate(p)
        require(operator is not None, "phone hold required")
    if operator is not None:
        operator.check()
    if p["purpose"] in PAIR:
        journal.check_prior(p)
        if p["purpose"] == FIVE:
            require(len(pcm) == 516096 and 0 < max(map(abs, memoryview(pcm).cast("h"))) <= 1638,
                    "invalid 5% diagnostic PCM")
    if p["purpose"] in (*PROBES, ZERO):
        require(len(pcm) == 516096 and not any(pcm), "nonzero diagnostic PCM")
    audio = Audio(pcm)  # exclusive reservation even for the silent trial
    try:
        baseline = requires_baseline_mixer(p)
        if p["purpose"] in DIAGNOSTICS or baseline:
            require(codec is not None and not radio.asserted(), "mixer check needs RX")
            with sweep_mixer(codec, muted=p["purpose"] == MUTED, baseline_only=baseline,
                             confirm_rx=lambda: not radio.asserted()) as check:
                return run_reserved(journal, radio, p, audio, console, operator, check)
        return run_reserved(journal, radio, p, audio, console, operator, None)
    finally:
        audio.abort()
        audio.closed()


def run_reserved(journal, radio, p, audio, console, operator, mixer_check):
    path = ROOT / "operator.sock"
    try:
        session = Session(radio, audio, journal, p)
        session.mixer_check = mixer_check
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, lambda *_: setattr(session, "stopping", True))
        with socket.socket(socket.AF_UNIX) as listener:
            path.unlink(missing_ok=True)
            listener.bind(str(path))
            listener.listen(1)
            if operator is not None:
                operator.start_client(session)
            readers = [listener] if console is None else [listener, console]
            while session.window(8):
                if operator is not None:
                    operator.check()
                ready = select.select(readers, [], [], 0.05)[0]
                if console is not None and console in ready:
                    break
                if listener in ready:
                    conn, _ = listener.accept()
                    path.unlink()
                    with conn:
                        pid, uid, _ = struct.unpack(
                            "3i",
                            conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12),
                        )
                        require(
                            uid == os.geteuid() and os.path.samefile("/proc/%d/exe" % pid, MODEM),
                            "untrusted MCP peer",
                        )
                        serve(conn, session, console, operator)
                    print(json.dumps(session.status()))
                    return session
            raise ValueError("arm expired or cancelled")
    finally:
        path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["serve", "recover"])
    args = parser.parse_args()
    os.umask(0o077)
    require(sys.stdin.isatty() and sys.stdout.isatty(), "local operator terminal required")
    journal = Journal(ROOT)
    with connection() as (radio, codec, identity):
        if args.action == "recover":
            return local_review(journal, radio, identity)
        p, pcm = prepare(journal, radio, identity)
        require(p["purpose"] not in (CHECK, *DIAGNOSTICS), "phone hold required")
        print(json.dumps(p, indent=2))
        print(
            "Verify VFO, dial 7098500 USB, split/RIT off, correct load, meters, "
            "amp bypass, manual stop, authority and clear channel. Enter stops after arm."
        )
        if p["purpose"] == "field-frame":
            print("Confirm match, antenna clearance, live receiver capture and station ID plan.")
        else:
            print("Verify dummy load selected and antenna disconnected.")
        phrase = "ARM " + p["purpose"] + " " + p["frame_id"]
        require(input("Type " + phrase + " to confirm: ") == phrase, "not armed")
        run_armed(journal, radio, p, pcm, console=sys.stdin)


if __name__ == "__main__":
    main()
