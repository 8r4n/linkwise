"""Audit one unscored WWVB receiver visit and look for an exact Linkwise frame."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import io
import json
import wave
from pathlib import Path

import numpy as np

import bracket
import wwvb_time
from analysis import RATE, SEARCH, Detector, baseband, decode, digest, pcm, read_audio
from bracket import check


def pacing(rows, target, raw):
    """Compare the two adjacent 250-packet windows with the largest change."""
    width = 250
    arrivals = np.array([r[0] for r in rows])
    lag = arrivals - np.arange(len(rows)) * bracket.BLOCK * 1000 / bracket.RATE
    # Work in batches to bound memory on small hosts.
    floors = []
    for start in range(0, len(rows) - width + 1, 256):
        windows = [lag[i:i+width] for i in range(start, min(start+256, len(rows)-width+1))]
        floors.extend(np.percentile(windows, 5, axis=1))
    changes = np.subtract(floors[width:], floors[:-width])
    i = int(np.argmax(abs(changes)))
    samples = np.frombuffer(raw, dtype="<i2").astype(float).reshape(-1, bracket.BLOCK)
    check(len(samples) == bracket.BLOCKS, "wrong PCM count")
    powers = np.mean(samples ** 2, axis=1)
    check(np.min(powers) > 0, "silent audio block")
    peak = int(np.argmax(powers))
    return dict(window_packets=width, shift_ms=round(float(changes[i]), 3),
                boundary_packet=i+width, phase=rows[i+width][6],
                boundary_relative_to_target=i+width-target[0][-1],
                max_interarrival_ms=round(float(np.max(np.diff(arrivals))), 3),
                loudest_target_block=peak,
                peak_above_median_db=round(float(10*np.log10(powers[peak]/np.median(powers))), 2))


def search(x, template):
    """Search the entire recording for a relative alignment without a UTC prior."""
    y = baseband(x)
    ref = baseband(template)
    detector = Detector(ref)
    last = len(y) - len(ref)
    check(last >= 2 * SEARCH, "recording too short")
    best = None
    for left in range(0, last+1, SEARCH*2):
        center = min(left+SEARCH, last-SEARCH)
        match = detector.find(y, center)
        if best is None or match["score"] > best["score"]:
            best = dict(score=match["score"], offset_hz=match["offset_hz"],
                        relative_ms=center+match["lag_ms"])
    return best


def exact_frames(report, expected):
    return [dict(start_sample=f["samples"]["start"], end_sample=f["samples"]["end"])
            for f in report["bw500_data_frames"]
            if all(f[k] == expected[k] for k in ("level", "control", "payload_hex"))]


def decode_all(binary, audio, oracle):
    """Give each third of the recording a full frame of context on both sides."""
    margin = oracle["samples"] + RATE
    count = len(audio)

    def part(i):
        lower, upper = i*count//3, (i+1)*count//3
        left, right = max(0, lower-margin), min(count, upper+margin)
        clip = audio[left:right]
        report = decode(binary, pcm(clip), len(clip))
        positions = exact_frames(report, oracle["expected"])
        return [dict(start_sample=f["start_sample"]+left, end_sample=f["end_sample"]+left)
                for f in positions if lower <= f["start_sample"]+left < upper]

    with ThreadPoolExecutor(max_workers=3) as pool:
        return [match for group in pool.map(part, range(3)) for match in group]


def audit(folder, reference, binary):
    trace = json.loads((folder / "trace.json").read_bytes())
    result = json.loads((folder / "result.json").read_bytes())
    check(trace.get("reception_only") is True and result["reception_only"] is True and
          result["field_eligible"] is False, "expected an unscored visit")
    rows, target, _ = bracket.check_packets(trace, wwvb_time.DIAL)
    try:
        timing = wwvb_time.measure(trace)
    except ValueError as error:
        timing = dict(interval_ok=False, timing_error=str(error), absolute_timing_verified=False)
    check(all(result[k] == v for k, v in timing.items()), "timing replay differs")
    audio = (folder / "target.wav").read_bytes()
    check(digest(audio) == result["audio_sha256"], "changed recording")
    with wave.open(io.BytesIO(audio)) as f:
        check(f.getparams()[:4] == (1, 2, bracket.RATE, bracket.BLOCKS * bracket.BLOCK),
              "wrong WAV format")
        packet_stats = pacing(rows, target, f.readframes(f.getnframes()))
    _, x = read_audio(audio, headroom=True)
    data = (reference / "reference.wav").read_bytes()
    oracle = json.loads((reference / "oracle.json").read_bytes())
    check(digest(data) == oracle["sha256"] and digest(binary.read_bytes()) == oracle["binary_sha256"],
          "reference or binary changed")
    _, template = read_audio(data, reference=True)
    check(len(template) == oracle["samples"] and
          len(exact_frames(oracle["verification"], oracle["expected"])) == 1, "invalid oracle")
    alignment = search(x, template)
    matches = decode_all(binary, x, oracle)
    return dict(field_eligible=False, absolute_timing_verified=False, interval_ok=timing["interval_ok"],
                audio_sha256=digest(audio), reference_sha256=digest(data), pacing=packet_stats,
                strongest_alignment=alignment, exact_frames=matches, sample_rate_hz=RATE,
                outcome="exact_bytes" if matches else "no_exact_decode")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("reference", type=Path)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.folder, args.reference, args.binary), indent=2, allow_nan=False))
