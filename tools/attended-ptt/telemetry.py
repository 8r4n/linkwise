"""IC-7200 snapshots from timestamped observations. No CAT writes or PTT access."""

import datetime
import math
import time

from ic7200 import READS, bcd, require

# Calibration knots from Hamlib 4.7.2, rigs/icom/ic7200.c, model 3061.
CURVE = "Hamlib 4.7.2 IC-7200/3061"
POWER = ((0, 0), (21, 5), (43, 10), (65, 15), (83, 20), (95, 25), (105, 30),
         (114, 35), (124, 40), (143, 50), (183, 75), (213, 100), (255, 120))
SWR = ((0, 1), (48, 1.5), (80, 2), (120, 3), (240, 6))
SIGNAL = ((0, -54), (120, 0), (241, 60))
RX = {
    "rawstr": "level:RAWSTR", "agc": "level:AGC", "rf_gain": "level:RF",
    "preamp": "level:PREAMP", "att": "level:ATT", "sql": "level:SQL",
    "width": "passband_hz", "pbt_in": "level:PBT_IN", "pbt_out": "level:PBT_OUT",
    "nr": "function:NR", "nb": "function:NB", "anf": "function:ANF", "mn": "function:MN",
    "nr_level": "level:NR", "nb_level": "level:NB",
}


def curve(raw, knots):
    for (x, a), (y, b) in zip(knots, knots[1:]):
        if raw <= y:
            return a + (b - a) * (raw - x) / (y - x)
    return knots[-1][1]


def collect_rx(radio):
    """Optional preflight only, before the operator can hold. No fallback on link loss."""
    require(not radio.asserted() and radio.read("mode") == "0102", "expected USB RX")
    samples = []
    for name in RX:
        try:
            raw = radio.read(name)
        except ValueError as error:
            if str(error) != "rejected query " + READS[name]:
                raise
            raw = None
        samples.append(dict(event="receiver", field=name, raw=raw, monotonic_ns=time.monotonic_ns()))
    require(not radio.asserted(), "lost RX")
    return samples


def rx_value(name, raw):
    if raw is None:
        return None, "unknown"
    if name in ("rawstr", "rf_gain", "sql", "pbt_in", "pbt_out", "nr_level", "nb_level"):
        code = bcd(raw)
        if name == "rawstr":
            return code, "raw"
        return round(code / 255, 6), "fraction"
    require(len(raw) == 2 and raw.isdecimal(), "bad RX code")
    code = int(raw)
    if name == "width":
        require(code <= 40, "bad SSB filter")
        return (code + 1) * 50 if code < 10 else (code - 4) * 100, "Hz"
    if name == "agc":
        return {0: 0, 1: 2, 2: 3}.get(code), "Hamlib code"
    if name == "att":
        return code, "dB"
    require(code in (0, 1), "bad switch")
    if name == "preamp":
        return 10 * code, "dB"
    return bool(code), "bool"


def stamp(ns):
    return datetime.datetime.fromtimestamp(ns / 1e9, datetime.timezone.utc).isoformat()


def snapshot(kind, sid, profile, events, now=None, wall=None):
    """Render live events or replay an immutable journal at a supplied clock pair."""
    require(kind in ("tx", "rx", "audio"), "unknown telemetry group")
    now = time.monotonic_ns() if now is None else now
    wall = time.time_ns() if wall is None else wall
    times = {e["event"]: e["monotonic_ns"] for e in events}
    fields = {}

    def phase(t):
        for event, label in (("release_requested", "release"), ("alsa_first", "playback"),
                             ("play", "play_requested"), ("tx", "lead_in")):
            if event in times and t >= times[event]:
                return label
        return "preflight"

    def put(key, value, unit, source, t=None, validity=None, ttl=None):
        age = (now - t) // 1_000_000 if t is not None and t <= now else None
        if age is None or value is None:
            value = None
            validity = validity or "missing"
        elif ttl is not None and age > ttl:
            validity = "stale"
        fields[key] = dict(value=value, unit=unit, source=source,
                           sampled_at_utc=stamp(wall - now + t) if age is not None else None,
                           age_ms=age, validity=validity or "valid",
                           phase=phase(t) if age is not None else "unknown")

    readings = {}
    latest = {}
    for e in events:
        if e["event"] in ("config", "receiver", "poll"):
            readings[e["field"]] = (e["raw"], e["monotonic_ns"])
        else:
            latest[e["event"]] = e

    # Never lose the release journal because a raw meter reply was malformed.
    for key in ("forward", "alc", "swr", "power"):
        if key in readings:
            try:
                bcd(readings[key][0])
            except ValueError:
                readings[key] = (None, readings[key][1])

    if kind == "rx":
        for key, name in RX.items():
            raw, t = readings.get(key, (None, None))
            source = "CI-V " + READS[key]
            try:
                value, unit = rx_value(key, raw)
            except ValueError:
                value, unit = None, "unknown"
            if key in ("agc", "preamp"):
                if key == "preamp":
                    put("preamp_enabled", bool(value) if value is not None else None,
                        "bool", source, t, ttl=5000)
                else:
                    put("agc_mode", {0: "off", 2: "fast", 3: "slow"}.get(value),
                        "mode", source, t, ttl=5000)
                # ic7200.c calls its 10 dB preamp mapping a guess.
                put(name, value, unit, CURVE + " / " + source, t,
                    "nominal" if key == "preamp" and value is not None else None, ttl=5000)
            else:
                put(name, value, unit, source, t, ttl=5000)
            if key == "rawstr":
                db = None
                if value is not None:
                    n = curve(value, SIGNAL)
                    db = int(math.copysign(math.floor(abs(n) + .5), n))
                put("level:STRENGTH", db, "dB relative to S9", CURVE + " / 1502", t, ttl=5000)

    if kind == "tx":
        put("requested_power", profile["power_code"], "CI-V code", "profile", times.get("armed"))
        for key in ("frequency", "mode", "power", "tuner", "dial_lock", "vox", "compressor",
                    "ptt", "forward", "swr", "alc"):
            raw, t = readings.get(key, (None, None))
            if key == "ptt" and "rx" in times:
                raw, t = "00", times["rx"]
            put(key, raw, "CI-V hex", "CI-V " + READS[key], t,
                ttl=400 if key in ("forward", "alc", "ptt", "swr") else 5000)
        raw, t = readings.get("power", (None, None))
        put("RFPOWER", bcd(raw) / 255 if raw else None, "setpoint fraction", "CI-V 140a", t, ttl=5000)
        raw, t = readings.get("forward", (None, None))
        fwd = bcd(raw) if raw else None
        resolved = fwd is not None and fwd > 1
        reason = "nominal" if resolved else "silent_range" if fwd is not None else "missing"
        watts = curve(fwd, POWER) if resolved else None
        put("RFPOWER_METER_WATTS", watts, "nominal W", CURVE + " / 1511", t, reason, 400)
        put("RFPOWER_METER", watts / 100 if resolved else None, "fraction of 100 W",
            CURVE + " / 1511", t, reason, 400)
        raw, s = readings.get("swr", (None, None))
        # Require a nearby forward reading from the same part of the burst.
        usable = (raw and resolved and fwd >= 21 and abs(s-t) <= 150_000_000
                  and phase(s) == phase(t) and max(s, t) <= now
                  and now - min(s, t) <= 400_000_000)
        put("swr_ratio", curve(bcd(raw), SWR) if usable else None, "ratio", CURVE + " / 1512", s,
            "nominal" if usable else "insufficient_forward" if raw else "missing", 400)
        put("rf_onset", None, "UTC", "independent RF detector")

    if kind == "audio":
        for key in ("normal_input", "data_input", "data", "usb_gain"):
            raw, t = readings.get(key, (None, None))
            put(key, raw, "CI-V hex", "CI-V " + READS[key], t, ttl=5000)
        put("requested_usb_gain", profile["usb_gain"], "CI-V code", "profile", times.get("armed"))
        put("gain_permille", profile["gain_permille"], "permille", "profile", times.get("armed"))
        mix = latest.get("mixer", {})
        for side in ("left", "right"):
            for suffix, unit in (("_db", "dB"), ("_muted", "bool")):
                key = side + suffix
                put(key, mix.get(key), unit, "ALSA PCM2901", mix.get("monotonic_ns"), ttl=400)
        pcm = latest.get("pcm", {})
        for key in ("peak", "rms"):
            v = pcm.get(key + "_counts")
            put(key + "_dbfs", 20*math.log10(v / 32768) if v else None, "dBFS",
                "scaled reference", pcm.get("monotonic_ns"))
        put("clip_samples", pcm.get("clips"), "samples", "scaled reference", pcm.get("monotonic_ns"))
        for name in ("play", "alsa_first", "drained"):
            t = times.get(name)
            put(name, (t-times["tx"])/1e6 if t and "tx" in times else None, "ms after TX reply",
                "host command" if name == "play" else "ALSA player", t)
        progress = latest.get("alsa_progress", {})
        put("submitted_frames", progress.get("frames"), "frames", "ALSA accepted",
            progress.get("monotonic_ns"), "lower_bound" if progress and "drained" not in times else None)
        put("underruns", latest.get("alsa_exit", {}).get("underruns"), "count",
            "ALSA EPIPE", times.get("alsa_exit"))

    return dict(session_id=sid, observed_at_utc=stamp(wall), fields=fields)
