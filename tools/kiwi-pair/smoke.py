"""Generate observations from frozen seeds and validate offline replays."""
import argparse
import json
import os
from pathlib import Path

import numpy as np

from bench import observed, scenario
from clockbench import prepare
from clockrx import ClockModem
from jointreplay import replay as joint
from replay import replay as fixed
from test_conflict import case


def require(value, message):
    if not value:
        raise RuntimeError(message)


def run(output):
    output.mkdir(parents=True, exist_ok=False)
    modem = ClockModem(os.environ["PAIR_LIB"])
    body, _, signals = scenario(modem, 6122701, 0, "flat")
    a, b = observed(signals, -15.0)
    np.savez_compressed(output / "flat.npz", a=a, b=b)
    with np.load(output / "flat.npz", allow_pickle=False) as f:
        flat = fixed(modem, f["a"], f["b"])
    require(flat["outputs"]["m"] == body.hex(), "flat sum failed")
    require(flat["outputs"]["a"] is None and flat["outputs"]["b"] is None,
            "unexpected single-site decode")
    truth, pair = case(modem)
    np.savez_compressed(output / "conflict.npz", a=pair[0], b=pair[1])
    conflict = fixed(modem, *pair)
    require(conflict["decision"] == "quarantine" and conflict["candidate"] is None
            and len(conflict["unique"]) == 2 and truth in conflict["unique"],
            "a conflicting message was not quarantined")

    event, sources, refs = prepare(modem, 6122722, 0, False)
    a, b = observed(sources["chirp"], -15.0)
    np.savez_compressed(output / "joint.npz", a=a, b=b, lf_a=refs[0], lf_b=refs[1])
    np.savez_compressed(output / "hf-only.npz", a=a, b=b)
    # Load a file in which the LF arrays do not even exist.
    with np.load(output / "hf-only.npz", allow_pickle=False) as f:
        hf, _ = joint(modem, [f["a"], f["b"]])
    with np.load(output / "joint.npz", allow_pickle=False) as f:
        both, _ = joint(modem, [f["a"], f["b"]], [f["lf_a"], f["lf_b"]])
    require("lf" not in hf and hf["joint"] == both["joint"], "HF changed with LF inputs")
    require(hf["joint"]["outputs"]["m"] == event["expected"] ==
            both["wwvb"]["outputs"]["m"], "joint or assisted replay failed")
    results = dict(flat=flat, conflict=conflict, hf=hf, assisted=both)
    (output / "replay.json").write_text(json.dumps(results, indent=2, allow_nan=False) + "\n")
    print("Synthetic Level 2: flat rescue, conflicting candidates quarantined, "
          "HF-only and assisted replays passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new synthetic example directory")
    run(parser.parse_args().output)
