"""Local attended station policy, one-use records, and exclusive audio."""

import array
import contextlib
import datetime
import fcntl
import hashlib
import io
import math
import json
import os
from pathlib import Path
import re
import select
import stat
import struct
import subprocess
import tempfile
import time
import wave

from fragments import LAYOUTS, reference
from ic7200 import require

PROFILE = Path("/etc/linkwise/attended.json")
ROOT = Path("/var/lib/linkwise/attended")
PLAYER = Path("/usr/local/libexec/linkwise-attended-player")
MODEM = Path("/usr/local/libexec/linkwise-attended-modem")
WAV = Path("/etc/linkwise/attended.wav")
RECORD = Path("/etc/linkwise/attended-record.bin")
DIAL = 7098500
CHECK = "reception-check"
# Hamlib 4.7.2 IC-7200 normalized endpoint. The operator watches the actual panel.
CHECK_ALC_STOP = 120
SWEEP = "dummy-sweep"
PROBE = "dummy-alc"
MUTED = "dummy-alc-muted"
PROBES = (PROBE, MUTED)
ONE = "dummy-alc-one"
ZERO = "dummy-pair-zero"
FIVE = "dummy-pair-five"
PAIR = (ZERO, FIVE)
DIAGNOSTICS = (SWEEP, ONE, *PROBES, *PAIR)
STEPS = (50, 100, 200, 400)
ON_DEMAND = "operator-start"
TWENTY_M_DIALS = (14105000, 14113500)
COMPARISON_DIALS = (7096500, *TWENTY_M_DIALS)
CHECK_DIALS = (*COMPARISON_DIALS, DIAL)


def approved_dial(purpose, dial_hz=None):
    if purpose == CHECK:
        require(type(dial_hz) is int and dial_hz in CHECK_DIALS, "unapproved check dial")
        return dial_hz
    require(dial_hz is None, "dial override outside reception check")
    return DIAL


def utc():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def trusted(path):
    for p in (path, *path.parents):
        meta = p.lstat()
        require(
            meta.st_uid == 0
            and not meta.st_mode & 0o022
            and (stat.S_ISREG(meta.st_mode) if p == path else stat.S_ISDIR(meta.st_mode)),
            "untrusted installation " + str(p),
        )


def requires_baseline_mixer(p):
    return p["purpose"] == CHECK and p["gain_permille"] in (200, 400, 600, 800)


def validate(p):
    strings = (
        "approval",
        "calibration",
        "device_sha256",
        "frame_id",
        "sha256",
        "purpose",
        "analyzer_floor",
        "power_calibration",
        "rehearsal",
    )
    limits = dict(
        power_code=(0, 255),
        usb_gain=(1, 255),
        max_forward_code=(1, 254),
        max_swr_code=(1, 254),
        max_watts=(1, 25),
        swr_hundredths=(101, 300),
        release_ms=(100, 800),
        lead_ms=(10, 300),
        gain_permille=(1, 1000),
        load_watts=(1, 100000),
        meter_watts=(1, 100000),
        from_s=(1, 9999999999),
        until_s=(1, 9999999999),
    )
    require(isinstance(p, dict) and "purpose" in p, "profile fields")
    reception = p["purpose"] == CHECK
    probe = p["purpose"] in PROBES
    sweep = p["purpose"] in DIAGNOSTICS
    if reception or sweep:
        strings = tuple(
            k for k in strings if k not in ("calibration", "analyzer_floor", "power_calibration")
        )
        del limits["meter_watts"]
    if sweep:
        limits["load_watts"] = (50, 100000)
        limits["power_code"] = (0, 0)
        limits["usb_gain"] = (239, 239)
        limits["max_forward_code"] = (1, 83)
        limits["max_swr_code"] = (1, 80)
        limits["release_ms"] = (100, 500)
    if p["purpose"] == ONE:
        limits.update(gain_permille=(50, 50), lead_ms=(120, 120), release_ms=(500, 500))
    if p["purpose"] in PAIR:
        gain = 0 if p["purpose"] == ZERO else 50
        limits.update(gain_permille=(gain, gain), lead_ms=(120, 120), release_ms=(500, 500),
                      max_forward_code=(1, 1))
    if probe:
        limits.update(gain_permille=(0, 0), max_forward_code=(1, 1), release_ms=(500, 500))
    if reception:
        del limits["load_watts"]
        limits["dial_hz"] = (min(CHECK_DIALS), max(CHECK_DIALS))
    # Keep the legacy 40 m, code 63 check and its watt limit separate.
    quarter = reception and p.get("power_code") == 63
    reduced_quarter = quarter and p.get("gain_permille") == 600
    if quarter and not reduced_quarter:
        limits["nominal_percent"] = (25, 25)
    setting_only = reception and (p.get("power_code") == 102 or reduced_quarter)
    if setting_only:
        del limits["max_watts"]
        strings += ("power_basis",)
        # The 40 m reduced-drive comparison is limited to nominal 25% RF.
        reduced = p.get("gain_permille") == 600
        if reduced:
            require(p.get("dial_hz") == 14113500 or (quarter and p.get("dial_hz") == 7096500),
                    "wrong reduced-drive dial")
        gain = 600 if reduced else 800
        percent = 25 if reduced_quarter else 40
        limits.update(nominal_percent=(percent, percent), gain_permille=(gain, gain),
                      usb_gain=(239, 239),
                      lead_ms=(100, 100), release_ms=(500, 500))
    ready = (reception or sweep) and p.get("start") == ON_DEMAND
    if ready:
        strings += ("start",)
        del limits["from_s"], limits["until_s"]
    if "fragment_mode" in p:
        mode = p["fragment_mode"]
        require(type(mode) is str and mode in LAYOUTS, "unknown transfer mode")
        require(setting_only and p.get("dial_hz") == 7096500
                and p.get("power_code") == 102 and p.get("gain_permille") == 800
                and "payload_text" not in p, "fragment requires the attended 40 m comparison")
        strings += ("fragment_mode", "transfer_sha256")
        limits["fragment_index"] = (0, LAYOUTS[mode].total - 1)
    if "payload_text" in p:
        require(setting_only and p.get("dial_hz") == 7096500
                and p.get("power_code") == 102 and p.get("gain_permille") == 800,
                "text requires the attended 40 m comparison")
        strings += ("payload_text",)
        payload_bytes(p)
    require(set(p) == set(strings) | set(limits), "profile fields")
    for k in strings:
        require(type(p[k]) is str and re.fullmatch(r"[A-Za-z0-9._/+:-]{1,120}", p[k]), k)
    for k, (low, high) in limits.items():
        require(type(p[k]) is int and low <= p[k] <= high, k)
    approved_dial(p["purpose"], p.get("dial_hz"))
    require(p["purpose"] in ("dummy-silent", "dummy-frame", "field-frame", CHECK, *DIAGNOSTICS), "purpose")
    if sweep and not probe and p["purpose"] != ZERO:
        require(p["gain_permille"] in STEPS, "unknown sweep step")
    initial = p["purpose"] in (ZERO, ONE) or (
        p["purpose"] == SWEEP and p["gain_permille"] == STEPS[0]
    )
    require(
        (sweep and (
            p["rehearsal"] == "none" if initial else re.fullmatch("[0-9a-f]{32}", p["rehearsal"])
        ))
        or (p["purpose"] in ("dummy-silent", CHECK) and p["rehearsal"] == "none")
        or (
            p["purpose"] in ("dummy-frame", "field-frame")
            and re.fullmatch("[0-9a-f]{32}", p["rehearsal"])
        ),
        "missing prior conducted session",
    )
    require(
        p["power_code"] != 0 or p["purpose"] != "field-frame",
        "minimum forbidden for qualified field stage",
    )
    if not ready:
        require(10 <= p["until_s"] - p["from_s"] <= 60, "approval interval")
    if reception and p["dial_hz"] in TWENTY_M_DIALS:
        require(setting_only, "20 m requires the nominal comparison profile")
    if setting_only:
        require(p["dial_hz"] in COMPARISON_DIALS, "wrong comparison dial")
        require(p["power_basis"] == "setting-only" and requires_baseline_mixer(p),
                "nominal RF setting required")
    if reception:
        require(
            (
                setting_only
                or p["power_code"] == 0
                or (
                    p["power_code"] == 63
                    and p["max_watts"] == 25
                    and p["gain_permille"] == 50
                    and p["dial_hz"] == 7096500
                )
            )
            and p["release_ms"] <= 500
            # Only the approved setting-only comparisons may opt into 95.
            # Existing 83 profiles keep their original stop on 84.
            and (p["max_forward_code"] <= 83 or (setting_only and p["max_forward_code"] == 95))
            and p["max_swr_code"] <= 80
            and (
                p["gain_permille"] <= 100
                or (requires_baseline_mixer(p) and (p["power_code"] == 0 or setting_only)
                    and (p["gain_permille"] != 600 or setting_only)
                    and p["usb_gain"] == 239 and p["dial_hz"] in COMPARISON_DIALS)
            ),
            "reception limits",
        )
    elif not sweep:
        require(min(p["load_watts"], p["meter_watts"]) >= p["max_watts"], "rating")
    require(re.fullmatch("H[A-F0-9]{8}", p["frame_id"]), "frame ID")
    if "fragment_mode" in p:
        require(re.fullmatch("[0-9a-f]{64}", p["transfer_sha256"]), "transfer digest")
    for k in ("device_sha256", "sha256"):
        require(re.fullmatch("[0-9a-f]{64}", p[k]), k)


def payload_bytes(p):
    """The single-use authorization ID remains independent of optional on-air text."""
    if "fragment_mode" in p:
        trusted(RECORD)
        return LAYOUTS[p["fragment_mode"]].packet(
            RECORD.read_bytes(), p["transfer_sha256"], p["fragment_index"]
        )
    if "payload_text" not in p:
        return p["frame_id"].encode("ascii")
    text = p["payload_text"]
    require(type(text) is str and re.fullmatch("[A-Z0-9]{1,9}", text), "payload text")
    return text.encode("ascii").ljust(9, b" ")


def waveform(p, data, modem):
    require(hashlib.sha256(data).hexdigest() == p["sha256"], "waveform changed")
    with wave.open(io.BytesIO(data)) as w:
        require(w.getparams()[:4] == (1, 2, 48000, 258048), "expected 5.376 s mono PCM16")
        samples = array.array("h", w.readframes(258048))
    if p.get("purpose") in (*PROBES, ZERO):
        require(p["gain_permille"] == 0 and len(samples) == 258048 and not any(samples),
                "silent reference required")
        return samples.tobytes()
    require(len(samples) == 258048 and 0 < max(map(abs, samples)) < 32767, "waveform level")
    expected = payload_bytes(p)
    level = 1
    if "fragment_mode" in p:
        layout = LAYOUTS[p["fragment_mode"]]
        level = layout.level
        require(data == reference(modem, layout, expected), "fragment waveform mismatch")
    # Verify exactly the audio to be played, after scaling.
    pcm = array.array("h", (round(x * p["gain_permille"] / 1000) for x in samples)).tobytes()
    with tempfile.TemporaryDirectory() as directory:
        f = Path(directory) / "burst.wav"
        with wave.open(str(f), "wb") as w:
            w.setparams((1, 2, 48000, 0, "NONE", ""))
            w.writeframes(pcm)
        result = subprocess.run(
            [str(modem), "decode-wav", "--bandwidth", "500", str(f)],
            capture_output=True,
            timeout=30,
            check=True,
            env={},
        )
    report = json.loads(result.stdout)
    (frame,) = report["bw500_data_frames"]
    require(
        report["sample_count"] == 258048
        and report["sample_rate_hz"] == 48000
        and frame["control"] == 153
        and frame["level"] == level
        and bytes.fromhex(frame["payload_hex"]) == expected,
        "decode mismatch",
    )
    return pcm


class Journal:
    """Closed by default on interrupted writes. Keep spent IDs across recovery."""

    def __init__(self, root):
        meta = root.lstat()
        require(
            stat.S_ISDIR(meta.st_mode) and meta.st_uid == os.geteuid() and not meta.st_mode & 0o077,
            "private station directory required",
        )
        self.root = root
        self.latch = root / "LOCKOUT"
        self.owner = (root / "owner").open("a")
        fcntl.flock(self.owner, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def save(self, name, value):
        with (self.root / name).open("x") as f:
            json.dump(dict(utc=utc(), **value), f, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        self.sync()

    def sync(self):
        fd = os.open(self.root, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def completed(self, session):
        try:
            first = json.loads((self.root / ("result-" + session)).read_text())["status"]
            last = json.loads((self.root / ("complete-" + session)).read_text())["status"]
        except FileNotFoundError:
            return False
        return all(
            status["session_id"] == session
            and status["phase"] == "closed"
            and status["ptt_released"] is True
            and status["fault"] is None
            for status in (first, last)
        )

    def check_prior(self, profile):
        """Only a successful and reviewed preceding stage can qualify the next."""
        if profile["purpose"] == FIVE:
            validate(profile)
            prior = profile["rehearsal"]
            review = json.loads((self.root / ("review-" + prior)).read_text())
            old = review["profile"]
            validate(old)
            result = json.loads((self.root / ("result-" + prior)).read_text())
            state, events = result["status"], result["events"]
            mixers = [e for e in events if e["event"] == "mixer"]
            require(
                self.completed(prior) and old["purpose"] == state["purpose"] == ZERO
                and review["session"] == prior and review.get("interface") == "phone"
                and review["operator_panel_rx"] is True and review["operator_audio_stopped"] is True
                and review["accepted"] is False and state["audio_complete"] is False
                and state["frame_id"] == old["frame_id"] != profile["frame_id"]
                and state["sha256"] == old["sha256"] != profile["sha256"]
                and old["approval"] != profile["approval"]
                and all(old[k] == profile[k] for k in (
                    "device_sha256", "power_code", "usb_gain", "load_watts", "max_watts",
                    "max_forward_code", "max_swr_code", "release_ms", "lead_ms", "swr_hundredths"
                ))
                and mixers and all(e["left_db"] == e["right_db"] == -10
                                   and e["left_muted"] is False and e["right_muted"] is False
                                   for e in mixers)
                and [e["peak_counts"] for e in events if e["event"] == "pcm"] == [0]
                and sum(e["event"] == "matched_window" for e in events) == 1
                and not (self.root / ("advanced-" + prior)).exists(),
                "need unused reviewed matched zero control",
            )
            return
        if profile["purpose"] in PROBES:
            validate(profile)
            prior = profile["rehearsal"]
            review = json.loads((self.root / ("review-" + prior)).read_text())
            old = review["profile"]
            validate(old)
            result = json.loads((self.root / ("result-" + prior)).read_text())
            state = result["status"]
            if profile["purpose"] == MUTED:
                mixers = [e for e in result["events"] if e["event"] == "mixer"]
                require(
                    self.completed(prior) and old["purpose"] == state["purpose"] == PROBE
                    and old["sha256"] == profile["sha256"] and state["audio_complete"] is False
                    and mixers and all(e["left_muted"] is False and e["right_muted"] is False
                                       and e["left_db"] == e["right_db"] == -10 for e in mixers)
                    and all(state["meters"][k] and state["meters"][k]["samples"] > 0
                            for k in ("alc", "forward", "swr")),
                    "need completed unmuted silent control",
                )
            else:
                require(
                    old["purpose"] == state["purpose"] == SWEEP and old["gain_permille"] == 50
                    and state["fault"] == "sweep endpoint alc" and state["meters"]["alc"]["peak"] == 9,
                    "need reviewed 5% lead-in ALC stop",
                )
            require(
                review["session"] == prior == state["session_id"]
                and old["frame_id"] == state["frame_id"] and old["sha256"] == state["sha256"]
                and review["operator_panel_rx"] is True and review["operator_audio_stopped"] is True
                and review["accepted"] is False and state["ptt_released"] is True
                and not any(e["event"] in ("play", "alsa_first") for e in result["events"])
                and all(old[k] == profile[k] for k in (
                    "device_sha256", "power_code", "usb_gain", "load_watts", "max_watts",
                    "max_swr_code", "release_ms", "lead_ms", "swr_hundredths"
                ))
                and not (self.root / ("advanced-" + prior)).exists(),
                "need unused matching reviewed control",
            )
            return
        if profile["purpose"] == SWEEP:
            validate(profile)
            prior = profile["rehearsal"]
            if prior == "none":
                return
            review = json.loads((self.root / ("review-" + prior)).read_text())
            old = review["profile"]
            validate(old)
            result = json.loads((self.root / ("result-" + prior)).read_text())["status"]
            require(
                self.completed(prior) and review["session"] == prior
                and review["operator_panel_rx"] is True and review["operator_audio_stopped"] is True
                and review["accepted"] is False and result["audio_complete"] is True
                and result["purpose"] == old["purpose"] == SWEEP
                and result["sha256"] == old["sha256"] and result["frame_id"] == old["frame_id"]
                and profile["gain_permille"] == 2 * old["gain_permille"]
                and all(old[k] == profile[k] for k in (
                    "device_sha256", "power_code", "usb_gain", "load_watts", "max_watts",
                    "max_forward_code", "max_swr_code", "release_ms", "lead_ms", "swr_hundredths"
                ))
                and all(result["meters"][k]["samples"] > 0 for k in ("alc", "forward", "swr"))
                and result["meters"]["alc"]["peak"] == 0 and result["meters"]["forward"]["peak"] <= 1
                and not (self.root / ("advanced-" + prior)).exists(),
                "prior sweep stopped or already used",
            )
            return
        if profile["purpose"] in (CHECK, ONE, ZERO):
            validate(profile)
            return
        if profile["purpose"] == "dummy-silent":
            return
        prior = profile["rehearsal"]
        stage = "dummy-silent" if profile["purpose"] == "dummy-frame" else "dummy-frame"
        review = json.loads((self.root / ("review-" + prior)).read_text())
        result = json.loads((self.root / ("result-" + prior)).read_text())
        status = result["status"]
        old = review["profile"]
        require(
            self.completed(prior)
            and review["session"] == prior == status["session_id"]
            and status["phase"] == "closed"
            and status["ptt_released"] is True
            and status["purpose"] == old["purpose"] == stage
            and status["frame_id"] == old["frame_id"]
            and status["sha256"] == old["sha256"]
            and review["accepted"] is True
            and review["operator_rf_quiet"] is True
            and (stage == "dummy-silent" or status["audio_complete"] is True),
            "prior session not qualified",
        )
        changing = {
            "from_s",
            "until_s",
            "frame_id",
            "sha256",
            "purpose",
            "approval",
            "rehearsal",
        }
        require(
            all(old[k] == v for k, v in profile.items() if k not in changing),
            "bench setup or calibration changed",
        )

    def consume(self, session, p):
        self.save(self.latch, dict(session=session, profile=p))
        self.save("spent-" + p["frame_id"], dict(session=session))
        if p["purpose"] in DIAGNOSTICS and p["rehearsal"] != "none":
            self.save("advanced-" + p["rehearsal"], dict(session=session))
        self.save(
            "approval-" + hashlib.sha256(p["approval"].encode()).hexdigest(),
            dict(session=session),
        )

    def recover(self, session, observations):
        record = json.loads(self.latch.read_text())
        require(record["session"] == session, "different incident")
        require(
            (self.root / ("spent-" + record["profile"]["frame_id"])).exists(),
            "incomplete journal needs manual incident review",
        )
        self.save("review-" + session, dict(observations, profile=record["profile"]))
        self.latch.unlink()
        self.sync()


class Audio:
    """The player owns the exclusive ALSA handle before any PTT assertion."""

    def __init__(self, pcm):
        samples = memoryview(pcm).cast("h")
        self.pcm = dict(
            peak_counts=max(map(abs, samples), default=0),
            rms_counts=math.sqrt(sum(x*x for x in samples) / max(1, len(samples))),
            clips=sum(abs(x) >= 32767 for x in samples),
        )
        self.calculated_ns = time.monotonic_ns()
        self.progress = 0
        self.first_ns = self.progress_ns = self.drained_ns = None
        self.underruns = None
        self.remainder = b""
        self.done = False
        trusted(PLAYER)
        fd = os.memfd_create("burst", os.MFD_ALLOW_SEALING)
        try:
            require(os.write(fd, pcm) == len(pcm), "short waveform")
            os.lseek(fd, 0, 0)
            fcntl.fcntl(
                fd,
                fcntl.F_ADD_SEALS,
                fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL,
            )
            self.child = subprocess.Popen(
                [str(PLAYER), str(os.getpid()), str(fd)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                bufsize=0,
                pass_fds=(fd,),
                env={},
            )
        finally:
            os.close(fd)
        try:
            require(
                select.select([self.child.stdout], [], [], 2)[0]
                and self.child.stdout.read(1) == b"R",
                "audio unavailable",
            )
            os.set_blocking(self.child.stdout.fileno(), False)
        except BaseException:
            self.abort()
            raise

    def start(self):
        require(self.child.poll() is None, "player exited")
        require(self.child.stdin.write(b"G") == 1, "player did not start")
        self.started = self.last = time.monotonic()

    def read_progress(self):
        chunk = self.child.stdout.read(32768)
        if not chunk:
            return
        packet = self.remainder + chunk
        size = len(packet) // 16 * 16
        self.remainder = packet[size:]
        for stamp, frames in struct.iter_unpack("=QQ", packet[:size]):
            require(not self.done and (self.progress_ns or 0) <= stamp <= time.monotonic_ns(),
                    "player timestamp")
            if frames == 0:
                require(self.progress == 258048, "incomplete player drain")
                self.done, self.drained_ns = True, stamp
            else:
                require(self.progress < frames <= min(258048, self.progress + 256),
                        "player progress")
                self.first_ns = self.first_ns or stamp
                self.progress_ns, self.progress = stamp, frames
            self.last = stamp / 1e9

    def complete(self):
        self.read_progress()
        rc = self.child.poll()
        if rc == 11:
            self.underruns = 1
            raise ValueError("ALSA underrun")
        require(time.monotonic() - self.last < 0.25 and rc in (None, 0), "audio stall or exit")
        if self.done and rc == 0:
            require(not self.remainder and time.monotonic() - self.started >= 5.30,
                    "early playback completion")
            self.underruns = 0
            return True
        return False

    def abort(self):
        if self.child.poll() is None:
            self.child.kill()

    def closed(self):
        try:
            rc = self.child.wait(timeout=0.1)
            if rc == 11:
                self.underruns = 1
            if not self.child.stdout.closed:
                try:
                    self.read_progress()
                except ValueError:
                    return False
            self.child.stdin.close()
            self.child.stdout.close()
            return True
        except subprocess.TimeoutExpired:
            return False


def expected(p):
    return dict(
        model="76",
        frequency=bytes.fromhex("%010d" % approved_dial(p["purpose"], p.get("dial_hz")))[
            ::-1
        ].hex(),
        mode="0102",
        data="0000",
        dial_lock="01",
        vox="00",
        compressor="00",
        auto_tune="00",
        ptt_tune="00",
        normal_input="03",
        data_input="03",
        power="%04d" % p["power_code"],
        usb_gain="%04d" % p["usb_gain"],
    )


def verify(radio, p, check=None, observe=None):
    require(not radio.asserted(), "radio already keyed")
    for field, value in expected(p).items():
        if check is not None:
            check()
        actual = radio.read(field)
        if observe:
            observe(field, actual)
        require(actual == value, "wrong " + field)
    tuner = radio.read("tuner")
    if observe:
        observe("tuner", tuner)
    if p["purpose"] in DIAGNOSTICS:
        require(tuner == "00", "bypass tuner on dummy load")
        require(all(radio.read(k) == "0000" for k in ("forward", "swr", "alc")), "idle meter")
    elif p["purpose"] == CHECK:
        require(tuner == "01", "tuner not engaged")
        require(
            radio.read("forward") == radio.read("swr") == radio.read("alc") == "0000",
            "unexpected idle meters",
        )
    else:
        require(tuner in ("00", "01"), "tuner busy")
    try:
        require(radio.read("split") == "00", "split active")
    except ValueError as e:
        # IC-7200 rejects the query. A local panel check is required at arm.
        if str(e) != "rejected query 0f":
            raise
    require(not radio.asserted(), "lost RX")


@contextlib.contextmanager
def sweep_mixer(codec, *, muted=False, confirm_rx=None, baseline_only=False):
    """Exclusive PCM2901 playback controls, 64-bit Linux sound/asound.h ABI."""
    require(struct.calcsize("l") == 8 and re.fullmatch("card[0-9]+", codec.name), "ALSA ABI")
    require(not muted or callable(confirm_rx), "RX confirmation required before unmute")
    path = "/dev/snd/controlC" + codec.name[4:]
    with open(path, "r+b", buffering=0) as control:
        # Kernel locks are bound to this open file and released on close.
        for num in (3, 4):
            fcntl.ioctl(control, 0x40405514, struct.pack("I60x", num))  # ELEM_LOCK

        def read(num, name):
            value = bytearray(1224)
            struct.pack_into("I", value, 0, num)
            fcntl.ioctl(control, 0xC4C85512, value)  # ELEM_READ
            require(value[16:60].split(b"\0")[0] == name, "wrong mixer element")
            return struct.unpack_from("qq", value, 72)

        def verify_gain(level, observe=None, expected_switch=1):
            enabled = read(3, b"PCM Playback Switch")[0]
            channels = read(4, b"PCM Playback Volume")
            if observe:
                observe(enabled, channels)
            require(enabled == expected_switch, "unexpected playback switch")
            require(channels == (level, level), "wrong mixer gain")

        def set_switch(enabled):
            value = bytearray(1224)
            struct.pack_into("I", value, 0, 3)
            struct.pack_into("q", value, 72, enabled)
            fcntl.ioctl(control, 0xC4C85513, value)
            verify_gain(108, expected_switch=enabled)

        def set_gain(level):
            value = bytearray(1224)
            struct.pack_into("I", value, 0, 4)
            struct.pack_into("qq", value, 72, level, level)
            fcntl.ioctl(control, 0xC4C85513, value)  # ELEM_WRITE
            verify_gain(level, expected_switch=int(not muted))

        verify_gain(108)
        if baseline_only:
            # The antenna check locks the idle controls without writing either one.
            require(not muted, "baseline check requires unmuted playback")
            yield lambda observe=None: verify_gain(108, observe)
            return
        try:
            if muted:
                set_switch(0)
            set_gain(118)
            yield lambda observe=None: verify_gain(118, observe, int(not muted))
        finally:
            # Restore attenuation while still muted. Never unmute on ambiguous RX.
            set_gain(108)
            if muted:
                require(confirm_rx() is True, "RX unknown, leave codec muted")
                set_switch(1)
