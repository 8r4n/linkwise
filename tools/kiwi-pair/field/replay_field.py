#!/usr/bin/env python3
"""Replay unaligned BW500 Level 1 I/Q windows, offline, with no network or radio."""
import argparse
import json
import os
from pathlib import Path
import sys

# Support isolated Python (-I) and working directories outside the checkout.
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

import numpy as np
from scipy.io import wavfile
from scipy.ndimage import maximum_filter1d
from scipy.signal import resample_poly

from field_l1 import LevelOne, N, WINDOW
from inputs import OFFSETS, load_manifest, write_manifest
from pair import FS
from processing import PAD, acquire
from scoring import EVAL, reference, summarize


def generate_demo(root, modem, count=3):
    """Strong synthetic frame with independent noise and one off-frame pulse."""
    root.mkdir(mode=0o700)
    # This message and all signal parameters are synthetic.
    body = bytes(range(9)) + bytes([153])
    source = modem.encode(body)
    pcm = np.rint(source * (20000. / np.max(abs(source)))).astype("<i2")
    wavfile.write(str(root/"reference.wav"), 48000, pcm)
    t = np.arange(len(source)) / 48000.
    base = resample_poly(2*source*np.exp(-2j*np.pi*1500*t), 1, 8)
    wave = np.pad(base, (PAD, PAD))
    wave /= np.max(abs(wave))
    t = np.arange(WINDOW) / FS
    rng = np.random.default_rng(731)
    shape = (len(OFFSETS), count, WINDOW)
    x = .024 * (rng.normal(size=shape) + 1j*rng.normal(size=shape))
    truth = [(5, -1.4, .04, .37), (-8, 1.0, -.06, .5), (12, 2., .02, .26)]
    for i, (delay, hz, drift, amplitude) in enumerate(truth[:count]):
        ph = (i+1)*.4 + 2*np.pi*(hz*t + .5*drift*t*t)
        x[0, i] += amplitude * np.roll(wave, delay) * np.exp(1j*ph)
    x[3, 1, 27000:27300] += .55 * (rng.normal(size=300) + 1j*rng.normal(size=300))
    np.save(root/"windows.npy", x.astype("<c8"), allow_pickle=False)
    return write_manifest(root, count, "synthetic")


def replay(path, modem):
    kind, x, ref = load_manifest(path)
    sites = list("ABC"[:x.shape[1]])
    # The two-site experiment used the untreated, pre-event controls.
    # The three-site replay adds two retrospective pulse treatments.
    raw = acquire(x, modem, sites, blank=False)
    filtered = acquire(x, modem, sites, blank=True) if len(sites) == 3 else None

    # All alignments, weights and receiver decisions are frozen before this step.
    basis = reference(modem, ref)
    keep = np.zeros((len(x), N), dtype=bool)
    info, outputs, _ = raw
    details = {"raw": info}
    scores = {"raw": summarize(outputs, sites, basis, keep)}
    if filtered is not None:
        info, outputs, lost = filtered
        details["blank"] = info
        scores["blank"] = summarize(outputs, sites, basis, keep)
        # Common-support check is for a control-only disturbance. Reject
        # changes to calibration or event samples rather than hiding errors.
        if np.any(lost[:3]):
            raise ValueError("pulse reached calibration or event; outside replay protocol")
        union = maximum_filter1d(lost.astype("u1"), size=121, axis=1) > 0
        scores["common_support"] = summarize(outputs, sites, basis, union)
    return dict(kind=kind, sites=sites, scope="offline diagnostics only",
                offsets_s=OFFSETS, sets={k: [OFFSETS[i] for i in ii] for k, ii in EVAL.items()},
                data_samples=int(basis[1].sum()), acquisition=details, scores=scores)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("manifest", nargs="?", type=Path, help="input JSON manifest")
    p.add_argument("--output", type=Path, help="new output JSON path")
    p.add_argument("--demo", type=Path, metavar="NEW_DIRECTORY",
                   help="generate and replay a seeded synthetic example")
    args = p.parse_args()
    if (args.manifest is None) == (args.demo is None):
        p.error("choose either MANIFEST --output NEW.json or --demo NEW_DIRECTORY")
    if args.manifest and args.output is None:
        p.error("--output NEW.json is required for a manifest")
    if not os.environ.get("PAIR_LIB"):
        p.error("build the native adapter and set PAIR_LIB to its trusted path")
    try:
        out = args.output or (args.demo / "results.json")
        if out.exists() or out.is_symlink():
            raise FileExistsError(f"refusing to overwrite {out}")
        modem = LevelOne(os.environ["PAIR_LIB"])
        path = args.manifest or generate_demo(args.demo, modem)
        with np.errstate(divide="raise", invalid="raise", over="raise"):
            result = replay(path, modem)
        name = "mrc/" + "+".join(result["sites"])
        if args.demo:
            trio = result["scores"]["blank"]["rows"][name]
            if trio["decode"] != "exact" or trio["gain_db"]["pooled"] <= 0:
                raise ValueError("synthetic example failed the recovery or gain check")
        encoded = json.dumps(result, indent=2, allow_nan=False)
        with out.open("x", encoding="utf-8") as f:
            f.write(encoded + "\n")
    except (OSError, AttributeError, ArithmeticError, ValueError, np.linalg.LinAlgError) as exc:
        p.error(str(exc))
    print(f"{result['kind']}, {len(result['sites'])} receivers, offline diagnostics")
    print("Raw unstable backgrounds:", result["acquisition"]["raw"]["unstable_background"])
    for mode, data in result["scores"].items():
        row = data["rows"][name]
        changes = " ".join(f"{key} {row['gain_db'][key]:+.5f}" for key in ("pre", "post", "pooled"))
        print(f"{mode} MRC, {row['decode']}, SNR gain (dB) {changes}")
    print("Details:", out)


if __name__ == "__main__":
    main()
