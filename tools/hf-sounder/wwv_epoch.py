"""Compare WWV time codes with Julian Starlink time. Offline unless --probe is set."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
from itertools import accumulate
import json
import math
import os
from pathlib import Path
import signal
from statistics import mean, median, pvariance
import subprocess
import time

from audit_stream import BLOCK, RATE, utc
from bracket import BLOCKS, PEER, calibrate, check, marker, windows
from marker_timing import measure

POSITIONS = (9, 19, 29, 39, 49, 59)
# NIST SP 432, Table 3.13. Bits in each decimal digit are least significant first.
FIELDS = {
    "minute": ((10, 4), (15, 3)),
    "hour": ((20, 4), (25, 2)),
    "day": ((30, 4), (35, 4), (40, 2)),
    "year": ((4, 4), (51, 4))
}


def decode(bits, *, partial_positions=False):
    """Return the epoch of the start of a WWV frame, assuming 2000–2099."""
    check(len(bits) == 60 and bits[0] == "-", "WWV frame reference")
    positions = [bits[i] for i in POSITIONS]
    check(positions.count("P") >= (4 if partial_positions else 6) and
          set(positions) <= {"P", "?"} and
          all(i in POSITIONS or b != "P" for i, b in enumerate(bits)), "WWV framing error")
    fields = {}
    for name, groups in FIELDS.items():
        value = 0
        for weight, (start, length) in enumerate(groups):
            digit = bits[start:start + length]
            check(set(digit) <= {"0", "1"}, f"ambiguous {name} bit")
            n = int(digit[::-1], 2)
            check(n <= 9, f"invalid {name} digit")
            value += 10**weight * n
        fields[name] = value
    year = 2000 + fields["year"]
    origin = datetime(year, 1, 1, fields["hour"], fields["minute"], tzinfo=timezone.utc)
    epoch = origin + timedelta(days=fields["day"] - 1)
    check(epoch.year == year, "invalid day of year")
    return int(epoch.timestamp())


def symbols(code, first, last):
    """Decode pulse ends without using the calendar or the station clock."""
    check(0 <= first < last <= len(code) * 120, "incomplete time code")
    check(all(len(r) == 3 and all(math.isfinite(v) for v in r) for r in code),
          "invalid sideband levels")
    # The two sidebands can fade differently or even change in opposite
    # directions. Test the local transition in each, preserving neither sign.
    def edge(t):
        score = 0
        for column in (0, 2):
            left = [r[column] for r in code[t-8:t-1]]
            right = [r[column] for r in code[t+1:t+8]]
            score += (mean(left) - mean(right))**2 / (1 + (pvariance(left) + pvariance(right))/2)
        return math.sqrt(score)

    bits = []
    strength = []
    for i in range(60):
        base = round((first + (last-first)*i/60) / 120)
        scores = [edge(base + t) for t in (20, 50, 80)]
        best, second, _ = sorted(scores, reverse=True)
        if i == 0:
            bits.append("-" if best < 2 else "?")
        elif best >= 2 and best - second >= 1:
            bits.append("01P"[scores.index(best)])
        else:
            bits.append("?")
        strength.append(best)
    check(median(strength) >= 2, "weak 100 Hz modulation")
    return "".join(bits), round(median(strength), 2)


def joint_epochs(left, right):
    """Combine only the repeated day/year bits for two frames on one day."""
    a, b = list(left), list(right)
    check(len(a) == len(b) == 60, "short WWV frame")
    # Refuse a date rollover. Minute and hour bits must be independently
    # readable, even when an adjacent minute would suggest their value.
    for field in ("day", "year"):
        for start, size in FIELDS[field]:
            for i in range(start, start + size):
                if a[i] == "?":
                    a[i] = b[i]
                if b[i] == "?":
                    b[i] = a[i]
                check(a[i] == b[i], "conflicting WWV calendar bits")
    return [decode("".join(bits), partial_positions=True) for bits in (a, b)]


def find_pair(tones):
    """Find a WWV marker pair across the entire stream with no arrival timestamps."""
    prefix = list(accumulate((row[0] for row in tones), initial=0))
    check(len(tones) > 12230, "short reference window")
    # 160 bins of tone against two adjacent 40-bin guards, scaled by 160.
    scores = {k: 3 * (prefix[k+160] - prefix[k]) - 2 * (prefix[k+200] - prefix[k-40])
              for k in range(40, len(tones)-200)}
    # Allow the same 50 ms spacing error as the ordinary packet audit.
    _, first, last = max((scores[i] + scores[j], i, j)
                         for i in range(40, len(tones)-200-11990)
                         for j in range(i+11990, min(len(tones)-200, i+12011)))
    return first * 60, last * 60


def frame(trace, phase, start, clocks):
    group = [p for p in trace["packets"] if p[6] == phase]
    tones = [r[1:] for r in trace["levels"] if r[0] == phase]
    code = [r[1:] for r in trace["code"] if r[0] == phase]
    check(len(code) == len(group) * BLOCK // 120, "missing sideband bins")
    first, last = find_pair(tones)
    bits, strength = symbols(code, first, last)
    ends = [marker(group, tones, start + i * 60, c) for i, c in enumerate(clocks)]
    check((first, last) == tuple(m["sample"] for m in ends), "blind marker search disagreement")
    ticks = measure([r[:6] for r in group], tones)["repeated_markers"]
    pair = next((t for t in ticks if t["tone_hz"] == 1000), None)
    check(pair is not None, "no WWV marker pair")
    check(pair["ticks_over_10_db"] >= 40, "insufficient second ticks")
    for i, m in enumerate(ends):
        packet = group[m["sample"] // BLOCK]
        m["packet_delay_ms"] = round(packet[1] + clocks[i]["offset_ms"]
                                     - (start + 60 * i) * 1000, 3)
        check(m["packet_delay_ms"] >= 0, "marker arrived before broadcast")
    return dict(symbols=bits, blind_search_agrees=True, median_edge_score=strength,
                ticks=pair["ticks_over_10_db"], markers=ends)


def sensitivity(packets, marker_sample, marker_ms, start_ms, ms_per_sample):
    """Conditional bounds from broadcast and packet causality, never a clock certificate."""
    # Explicit engineering scenario. The remote station does not attest these bounds.
    max_rate = RATE + RATE // 1000
    margin = 25
    dt = 1000 / max_rate
    first = packets[0][-1] * BLOCK
    # At most max_rate new samples per second, without duplication or synthesis.
    # The previous marker cannot be received before its emission (less edge error).
    earliest = marker_ms - margin + (first - marker_sample) * dt
    # Each packet must have been sampled by its arrival. A later packet can
    # tighten the upper limit if the first packet was queued in the network.
    upper = math.inf
    worst = -math.inf
    for i in reversed(range(len(packets))):
        end = (i + 1) * BLOCK - 1
        upper = min(upper, packets[i][1] + margin - end * dt)
        worst = max(worst, upper - start_ms + i * BLOCK * (dt - ms_per_sample))
    elapsed = (len(packets) * BLOCK - 1)
    lower = earliest - start_ms + min(0, elapsed * (dt - ms_per_sample))
    check(earliest <= upper and ms_per_sample >= dt, "inconsistent rate scenario")
    return dict(assumed_max_samples_s=max_rate, assumed_clock_error_ms=margin,
                assumed_marker_error_ms=margin, first_sample_earliest=utc(math.floor(earliest)),
                first_sample_latest=utc(math.ceil(upper)),
                all_samples_min_error_ms=math.floor(lower),
                all_samples_max_error_ms=math.ceil(worst),
                within_250_ms_under_assumptions=lower >= -250 and worst <= 250)


def evaluate(trace):
    fit = calibrate(trace, coded=True)
    pre, post = windows(trace["onset"])
    clocks = [trace["clocks"][0], *trace["extra_clocks"], trace["clocks"][1]]
    check(len(clocks) == 4 and all(
        c["peer"] == PEER and c["stratum"] == 1 and abs(c["offset_ms"]) <= 10 and
        0 <= c["delay_ms"] <= 25 for c in clocks), "Starlink snapshot failure")
    check(clocks[0]["utc_ms"] < (pre - 60) * 1000 < pre * 1000 < clocks[1]["utc_ms"]
          < trace["onset"] * 1000 < clocks[2]["utc_ms"] < post * 1000
          < (post + 60) * 1000 < clocks[3]["utc_ms"], "mistimed clock checks")
    residual = [c["utc_ms"] - c["monotonic_ms"] for c in clocks]
    check(max(residual) - min(residual) < 25, "station clock step")
    before = frame(trace, "before", pre - 60, clocks[:2])
    after = frame(trace, "after", post, clocks[2:])
    epochs = joint_epochs(before["symbols"], after["symbols"])
    check(epochs == [pre - 60, post], "WWV date or minute disagrees with Starlink")
    for data, epoch in zip((before, after), epochs):
        data["decoded_utc"] = utc(epoch * 1000)
    a, b = before["markers"]
    c, d = after["markers"]
    # Use both frame starts, with separate time fields and a shared date.
    # Check both unused ends against that mapping.
    start_epoch = epochs[0] * 1000
    slope = (epochs[1] * 1000 - start_epoch) / (c["stream_sample"] - a["stream_sample"])

    def mapped(index):
        return start_epoch + (index - a["stream_sample"]) * slope

    held_out = [round(mapped(m["stream_sample"]) - t * 1000, 3)
                for m, t in ((b, pre), (d, post + 60))]
    check(all(abs(err) <= 50 for err in held_out), "held-out epoch disagreement")
    target = [p for p in trace["packets"] if p[6] == "target"][:BLOCKS]
    zero = mapped(target[0][-1] * BLOCK)
    scenario = sensitivity(target, b["stream_sample"], pre * 1000, zero, slope)
    delays = [m["packet_delay_ms"] for m in (a, b, c, d)]
    return dict(before=before, after=after, utc_labels_match=True,
                marker_packets_within_250_ms=all(0 <= v <= 250 for v in delays),
                held_out_ms=held_out, packets=fit["packets"], target_blocks=len(target),
                browser_clock_range_ms=fit["browser_clock_range_ms"],
                reference_rate_hz=round(1000 / slope, 5),
                wwv_target_start_utc=utc(round(zero)), first_target_packet_arrival_utc=utc(target[0][1]),
                first_target_packet_lag_ms=round(target[0][1] - zero, 3),
                scenario=scenario, absolute_adc_timing_verified=False, field_eligible=False)


def control(trace):
    """Independent WWV-only minute, with no calendar combining."""
    rows = trace["packets"]
    clocks = trace["clocks"]
    first = trace["onset"] - 150
    check(trace.get("reference_only") is True and trace["reference_hz"] in (9999000, 14999000) and
          len(clocks) == 2 and rows and first % 60 == 0, "invalid control")
    check(all(c["peer"] == PEER and c["stratum"] == 1 and abs(c["offset_ms"]) <= 10
              and 0 <= c["delay_ms"] <= 25 for c in clocks) and
          clocks[0]["utc_ms"] - 2 <= rows[0][1] <= (first-2)*1000 and
          (first+71)*1000 <= rows[-1][1] <= clocks[1]["utc_ms"]+2 and
          abs((clocks[1]["utc_ms"]-clocks[0]["utc_ms"]) -
              (clocks[1]["monotonic_ms"]-clocks[0]["monotonic_ms"])) < 25,
          "control clock error")
    for i, row in enumerate(rows):
        mono, wall, seq, flags, size, rate, phase, carrier, clips, active, index = row
        check(i == index and (not i or ((seq-rows[i-1][2]) % 2**32 == 1
                                         and mono >= rows[i-1][0])) and
              flags in (0, 128) and size == 1034 and rate == RATE and phase == "before"
              and carrier == trace["reference_hz"] and clips == 0 and active is True, "bad control packet")
    skew = [r[1]-r[0] for r in rows]
    check(max(skew)-min(skew) < 25, "control clock step")
    result = frame(trace, "before", first, clocks)
    epoch = decode(result["symbols"], partial_positions=True)
    check(epoch == first, "control UTC disagreement")
    return dict(result, decoded_utc=utc(epoch*1000), packets=len(rows),
                utc_labels_match=True, absolute_adc_timing_verified=False, field_eligible=False)


def replay(path):
    raw = path.read_bytes()
    trace = json.loads(raw)
    result = control(trace) if trace.get("reference_only") else evaluate(trace)
    result["reference_carrier_hz"] = trace["reference_hz"] + 1000
    result["trace_sha256"] = hashlib.sha256(raw).hexdigest()
    result["ntp"] = [dict(utc=utc(c["utc_ms"]), offset_ms=round(c["offset_ms"], 3),
                          rtt_ms=round(c["delay_ms"], 3), stratum=c["stratum"])
                     for c in [trace["clocks"][0], *trace["extra_clocks"], trace["clocks"][1]]]
    return result


def probe(path, control_mhz=None):
    """One operator-invoked, bounded metadata visit. No recording or retries."""
    import bracket
    import kiwi_browser

    first = (int(time.time()) + 53 + 59) // 60 * 60
    markers = (0, 60) if control_mhz else (0, 60, 240, 300)
    check(all((first+t) % 3600 for t in markers), "hour marker in probe window")
    onset = first + 150

    def expire(*_):
        raise TimeoutError("WWV visit deadline")

    with path.open("x") as handle:
        previous = signal.signal(signal.SIGALRM, expire)
        try:
            signal.setitimer(signal.ITIMER_REAL, first + (80 if control_mhz else 320) - time.time())
            time.sleep(max(0, first - 50 - time.time()))
            check(time.time() <= first - 47, "late probe launch")
            with kiwi_browser.browser() as session:
                check(kiwi_browser.available(session), "receiver unavailable")
                fields = dict(line.split("=", 1) for line in
                              session.js("return document.body.innerText").splitlines() if "=" in line)
                status = {k: fields.get(k) for k in
                          ("gps_good", "fixes", "fixes_min", "sw_version", "date", "ant_connected")}
                trace, audio = bracket.observe(session, onset, 7100000, coded=True,
                                               control_mhz=control_mhz)
                check(not audio, "unexpected audio")
                trace["status"] = status
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous)
        json.dump(trace, handle, allow_nan=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--probe", action="store_true",
                        help="open a live UCSD metadata session and create a new trace")
    parser.add_argument("--control", type=int, choices=(10, 15),
                        help="with --probe, check one WWV minute at this MHz without a 40 m visit")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        check(not args.control or args.probe, "--control requires --probe")
        if args.probe:
            probe(args.trace, args.control)
        print(json.dumps(replay(args.trace), indent=2, allow_nan=False))
    except (ValueError, OSError, TypeError, IndexError, KeyError, OverflowError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
