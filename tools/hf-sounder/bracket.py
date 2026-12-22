"""One continuous, receive-only WWV or WWVB bracket on the public KK6UC web interface."""
import base64
from datetime import timezone
import json
import math
from pathlib import Path
import socket
import statistics
import struct
import subprocess
import time

from audit_stream import BLOCK, PACKET_BYTES, RATE, utc
from kiwi_browser import URL
from marker_timing import BIN_MS, SAMPLES, measure

PEER = "192.168.100.1"
BLOCKS = 2813
WWV = 10000000


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def clock_sample():
    def prop(name, command):
        return subprocess.check_output(["timedatectl", command, "-p", name, "--value"],
                                       timeout=3, text=True).strip()

    check(prop("NTPSynchronized", "show") == "yes" and
          prop("ServerAddress", "show-timesync") == PEER, "Starlink NTP not synchronized")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(2)
        sock.connect((PEER, 123))
        query = bytearray(48)
        query[0] = 0x23
        ns = time.time_ns()
        struct.pack_into("!Q", query, 40, ((ns << 32) // 10**9 + (2208988800 << 32)) % 2**64)
        sock.send(query)
        data = sock.recv(1024)
        end = time.time()
    check(len(data) >= 48 and data[24:32] == query[40:] and data[0] & 7 == 4 and
          data[0] >> 6 == 0 and data[1] == 1, "invalid Starlink response")
    rx, tx = [v / 2**32 - 2208988800 for v in struct.unpack("!QQ", data[32:48])]
    offset = 500 * ((rx - ns / 1e9) + (tx - end))
    delay = 1000 * ((end - ns / 1e9) - (tx - rx))
    check(rx <= tx and abs(offset) <= 10 and 0 <= delay <= 25, "clock quality")
    return dict(peer=PEER, stratum=data[1], utc_ms=end * 1000, offset_ms=offset,
                delay_ms=delay, monotonic_ms=time.monotonic() * 1000)


def ucsd(host):
    return host.lower().rstrip(".") == "kiwisdr.kk6uc.org"


def epoch_seconds(stamp):
    return int(stamp.replace(tzinfo=timezone.utc).timestamp())


def windows(onset):
    pre = (onset - 70) // 60 * 60
    post = (onset + 85 + 59) // 60 * 60
    # WWV uses a different tone at the hour.
    if pre % 3600 == 0:
        pre -= 60
    if post % 3600 == 0:
        post += 60
    return pre, post


def first_word(trace, pre, reception_only):
    """A missed word always disqualifies timing, even for an unscored recording."""
    import wwvb_time
    try:
        first = wwvb_time.word(trace, "before", pre)
        return dict(decoded_utc=first["utc"])
    except ValueError as error:
        if not reception_only:
            raise
        return dict(error=str(error), decoded_utc=None)


def observe(browser, onset, center, retain=False, coded=False, control_mhz=None, *,
            wwvb=False, progress=None, reception_only=False):
    """Return clock and packet evidence and, only on opt-in, the central PCM."""
    check(not reception_only or (wwvb and retain and progress), "invalid reception check")
    if wwvb:
        import wwvb_time
        pre, post = wwvb_time.windows(onset)
        check(not coded and control_mhz is None, "mixed timing references")
    else:
        pre, post = windows(onset)
    check(control_mhz is None or (coded and control_mhz in (10, 15)),
          "only 10 or 15 MHz WWV controls are supported")
    check(not (coded and retain), "time code probe is metadata only")
    dial = (control_mhz or 10) * 1000000 - 1000 if coded else WWV
    if wwvb:
        dial = wwvb_time.DIAL
    guard = 60 if coded else 0
    started = time.monotonic()
    epoch = time.time()
    trace = dict(onset=onset, center_hz=center, packets=[], levels=[], clocks=[])
    if coded:
        trace.update(code=[], reference_hz=dial, extra_clocks=[])
    if wwvb:
        trace.update(code=[], reference_hz=dial, timing="WWVB", clock_failures=[])
        if reception_only:
            trace["reception_only"] = True
    audio = bytearray()

    def record_clock():
        for attempt in range(3):
            try:
                trace["clocks"].append(clock_sample())
                return
            except (ValueError, OSError) as error:
                if not wwvb or attempt == 2:
                    raise
                trace["clock_failures"].append(str(error))
                time.sleep(0.4)

    milestones = iter((5, 15, 30, 45, 60, 90, 120))
    next_report = next(milestones)

    def until(target):
        nonlocal next_report
        while True:
            now = time.time()
            check(abs(now - epoch - (time.monotonic() - started)) < .025, "host clock step")
            check(now < post + (75 if wwvb else guard + 25), "visit deadline")
            out = browser.js("""
                const r=window.lwSession;
                return [r.fault || r.socket!==ws_snd || r.socket.readyState!==1,
                        r.packets.splice(0),r.levels.splice(0),r.pcm.splice(0),r.code.splice(0)];""")
            check(not out[0], "socket, format or settings changed")
            trace["packets"].extend(out[1])
            trace["levels"].extend(out[2])
            if coded or wwvb:
                trace["code"].extend(out[4])
            if wwvb and now * 1000 - trace["clocks"][-1]["utc_ms"] >= 60000:
                record_clock()
            for block in out[3]:
                audio.extend(base64.b64decode(block, validate=True))
            if progress and wwvb and retain and len(audio) >= next_report * RATE * 2:
                rows, received, _ = check_packets(trace, dial, partial=True)
                blocks = min(len(received), BLOCKS)
                check(len(audio) == blocks * BLOCK * 2, "live PCM length mismatch")
                progress(dict(phase="recording", dial_hz=center-1500, packets=len(rows),
                              saved_blocks=blocks, seconds=round(blocks * BLOCK / RATE, 3),
                              last_arrival_ms=rows[-1][1], field_eligible=False))
                next_report = next(milestones, float("inf"))
            delay = target - time.time()
            if delay <= 0:
                break
            time.sleep(min(delay, 1))

    def tune(hz):
        browser.js(f"ext_tune({hz / 1000},'usb',ext_zoom.CUR,0,300,2600);return true;")

    browser.nav(URL + f"?f={dial / 1000:.2f}usbz10&pb=300,2600")
    time.sleep(4)
    for _ in range(10):
        if "Click to start" in browser.js("return document.body.innerText.slice(-150)"):
            el = browser.cmd("FindElement", {"using": "css selector",
                             "value": '[onclick*="play_button_click_cb"]'})["value"]
            browser.cmd("ElementClick", {"id": next(iter(el.values()))})
        if browser.js("return typeof audio_ext_sequence!='undefined' && audio_ext_sequence>1"):
            break
        time.sleep(1)
    else:
        raise ValueError("no receiver audio")
    tune(dial)
    browser.js("toggle_or_set_compression(toggle_e.SET,0);manGain=50;toggle_or_set_agc(0);return true;")
    time.sleep(5)
    record_clock()
    check(time.time() <= pre - guard - 3, "late start")
    script = Path(__file__).with_name("bracket.js").read_text()
    script = "const wwvbTime=" + json.dumps(wwvb) + ";\n" + script
    script = "const timeCode=" + json.dumps(coded) + ";\n" + script
    browser.js("const retainPcm=" + json.dumps(retain) + ";\n" + script + "\nreturn true;")
    until(pre + (64 if wwvb else 13))
    if control_mhz is not None:
        record_clock()
        trace["reference_only"] = True
        return trace, audio
    # Require the first word before proceeding on all timed visits.
    if wwvb:
        first = first_word(trace, pre, reception_only)
        if progress:
            progress(dict(phase="before", field_eligible=False, **first))
    elif coded:
        trace["extra_clocks"].append(clock_sample())
    else:
        marker(trace["packets"], [r[1:] for r in trace["levels"]], pre, trace["clocks"][0])
    browser.js("window.lwSession.phase='transition';return true;")
    tune(center - 1500)
    until(onset - 50)
    browser.js("window.lwSession.phase='target';return true;")
    until(onset + 72)
    browser.js("window.lwSession.phase='transition';return true;")
    tune(dial)
    until(onset + 78)
    browser.js("window.lwSession.phase='after';return true;")
    if coded:
        trace["extra_clocks"].append(clock_sample())
    until(post + (65 if wwvb else guard + 13))
    record_clock()
    check(len(audio) == (BLOCKS * 1024 if retain else 0), "incomplete PCM")
    return trace, audio


def marker(rows, bins, minute, clock):
    marks = measure([r[:6] for r in rows], bins)["candidates"]
    valid = [m for m in marks if m["minute_utc"] == utc(minute * 1000) and m["candidate"]]
    check(len(valid) == 1 and valid[0]["tone_hz"] == 1000, "missing or ambiguous WWV marker")
    mark = valid[0]
    ticks = 0
    for second in range(1, 10):
        i = mark["sample"] // SAMPLES + second * RATE // SAMPLES
        check(i + 7 <= len(bins), "short WWV guard")
        peak = max(b[0] for b in bins[i-2:i+3])
        floor = statistics.median(b[0] for b in bins[i-6:i-2] + bins[i+3:i+7])
        ticks += peak - floor >= 10
    check(ticks >= 5, "weak WWV second ticks")
    return dict(mark, ticks=ticks, stream_sample=rows[0][-1] * BLOCK + mark["sample"],
                delay_ms=round(mark["apparent_delay_ms"] + clock["offset_ms"], 3))


def check_packets(trace, dial, *, partial=False):
    """Validate the continuous socket independently of reference decoding."""
    rows = trace["packets"]
    phases = []
    residuals = []
    retunes = []
    for i, row in enumerate(rows):
        mono, wall, seq, flags, size, rate, phase, carrier, clips, active, index = row
        check(all(type(v) in (float, int) and math.isfinite(v) for v in (mono, wall)),
              "invalid packet timestamp")
        if not phases or phase != phases[-1]:
            phases.append(phase)
        check(index == i and type(seq) is int and 0 <= seq < 2**32 and
              (not i or (seq - rows[i-1][2]) % 2**32 == 1 and mono >= rows[i-1][0]),
              "packet discontinuity")
        allowed = 128 | (5 if phase == "transition" else 0)
        check(size == PACKET_BYTES and rate == RATE and not flags & ~allowed and
              clips == 0 and active is True, "invalid SND packet")
        if flags & 4:
            retunes.append((len(phases), carrier))
        if phase != "transition":
            check(carrier == (trace["center_hz"] - 1500 if phase == "target" else dial),
                  "tuning mismatch")
        residuals.append(wall - mono)
    expected = ["before", "transition", "target"]
    changes = [(2, trace["center_hz"] - 1500)]
    if not partial:
        expected.extend(["transition", "after"])
        changes.append((4, dial))
    check(phases == expected, "incomplete visit")
    check(retunes == changes, "unconfirmed retune")
    clock_range = max(residuals) - min(residuals)
    check(clock_range < 25, "browser clock step")
    target = [r for r in rows if r[6] == "target"]
    check(partial or len(target) >= BLOCKS, "short target")
    return rows, target, clock_range


def calibrate(trace, *, coded=False):
    """Map stream samples to WWV epochs. No absolute path bound is inferred."""
    pre, post = windows(trace["onset"])
    guard = 60 if coded else 0
    dial = WWV - 1000 if coded else WWV
    check(trace.get("reference_hz", WWV) == dial, "wrong reference profile")
    clocks = trace["clocks"]
    check(len(clocks) == 2, "need two Starlink checks")
    for c in clocks:
        check(c["peer"] == PEER and c["stratum"] == 1 and abs(c["offset_ms"]) <= 10
              and 0 <= c["delay_ms"] <= 25, "clock quality")
    c0, c1 = clocks
    check(abs((c1["utc_ms"] - c0["utc_ms"]) -
              (c1["monotonic_ms"] - c0["monotonic_ms"])) < 25, "host clock step")
    rows, target, clock_range = check_packets(trace, dial)
    check(c0["utc_ms"] - 2 <= rows[0][1] <= (pre - 2) * 1000 and
          (post + 11) * 1000 <= rows[-1][1] <= c1["utc_ms"] + 2 and
          c0["utc_ms"] >= (pre - guard - 51) * 1000 and c1["utc_ms"] <= (post + guard + 25) * 1000,
          "invalid arrival timeline")
    marks = []
    for phase, minute, clock in zip(("before", "after"), (pre, post), clocks):
        group = [r for r in rows if r[6] == phase]
        bins = [r[1:] for r in trace["levels"] if r[0] == phase]
        marks.append(marker(group, bins, minute, clock))
    a, b = marks
    delta = b["delay_ms"] - a["delay_ms"]
    span = b["stream_sample"] - a["stream_sample"]
    slip = 1000 * (span - RATE * (post - pre)) / RATE
    check(abs(delta) <= 50 and abs(slip) <= 50, "WWV checks disagree")
    # Interpolate by sample number, independent of instantaneous network jitter.
    pos = target[0][-1] * BLOCK - a["stream_sample"]
    start = pre + pos * (post - pre) / span
    check(abs(start - trace["onset"] + 50) < 2, "target start outside guard")
    lag = a["delay_ms"] + delta * (trace["onset"] - pre) / (post - pre)
    allowance = max(abs(c["offset_ms"]) + c["delay_ms"] / 2 for c in clocks)
    return dict(before=a, after=b, effective_delay_ms=round(lag, 3),
                delay_change_ms=round(delta, 3), sample_slip_ms=round(slip, 3),
                start_utc=utc(start * 1000).replace("+00:00", "Z"),
                target_packets=len(target), packets=len(rows), browser_clock_range_ms=clock_range,
                observed_allowance_ms=math.ceil(allowance + BIN_MS + abs(delta) + abs(slip)),
                absolute_timing_verified=False)


def acquire(onset, center, *, wwvb=False, progress=None, reception_only=False):
    """One authorized attempt in the single-threaded listener process."""
    import signal
    import kiwi_browser

    def expire(*_):
        raise TimeoutError("reference session deadline")

    if wwvb:
        import wwvb_time
        pre, post = wwvb_time.windows(onset)
    else:
        pre, post = windows(onset)
    check(pre - 50 <= time.time() <= pre - 47, "outside reference launch window")
    old = signal.signal(signal.SIGALRM, expire)
    try:
        signal.setitimer(signal.ITIMER_REAL, post + (75 if wwvb else 20) - time.time())
        with kiwi_browser.browser() as session:
            check(kiwi_browser.available(session), "no free KK6UC channel")
            return observe(session, onset, center, retain=True, wwvb=wwvb,
                           progress=progress, reception_only=reception_only)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)


def field_result(trace, onset, center, residual):
    check(trace["onset"] == onset and trace["center_hz"] == center, "wrong WWV visit")
    check(type(residual) in (float, int) and 0 < residual <= 250, "missing residual bound")
    result = calibrate(trace)
    uncertainty = result["observed_allowance_ms"] + residual
    check(uncertainty <= 250, "WWV timing budget exceeded")
    return dict(result, residual_bound_ms=residual, uncertainty_ms=uncertainty)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Replay paired WWV checks offline.")
    parser.add_argument("trace", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(calibrate(json.loads(args.trace.read_bytes())), indent=2, allow_nan=False))
    except (ValueError, OSError, TypeError, IndexError, KeyError, OverflowError) as exc:
        parser.error(str(exc))
