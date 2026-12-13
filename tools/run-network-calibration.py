#!/usr/bin/env python3
"""Run a declared matrix of paced BW500 trials and retain every outcome.

Requires Python 3.9+, release builds of linkwise-network/linkwise-modemd, and the
verified BW500 profile from tools/fetch-modem-profile.py. Uses isolated loopback
sockets and temporary station databases inside the evidence directory. No radio,
native audio device, stock Windows modem or network service is opened.

Example from the repository root:
  python3 tools/run-network-calibration.py NETWORK MODEM PROFILE \
    --output /path/to/new-evidence-directory

The default plan is the frozen 2026-12-13 ten-trial matrix. Each trial is executed
serially, including actual sample-duration pacing, so a run can take 20 minutes.
Each output contains raw PCM records, command/application events, payloads,
database state, process logs and a result. The run index includes failures and
exit codes. Existing evidence is never overwritten. A failure does not suppress
the remaining trials. The program exits nonzero if any trial fails.

Use tools/analyze-network-calibration.py to fit the clean training trials and
evaluate held-out predictions and the declared synthetic contact-policy cases.
This utility measures a software loopback path. Physical RF, audio presentation,
PTT, propagation, energy and operational station timing require other tests.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import time


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main():
    repository = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("network", "modem", "profile"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--plan", type=Path, default=repository / "docs/testing/data/network-calibration-2026-12-13/plan.json")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--stage-timeout", type=float, default=300)
    args = parser.parse_args()
    for name in ("network", "modem", "profile", "plan"):
        setattr(args, name, getattr(args, name).resolve(strict=True))
    plan = json.loads(args.plan.read_text())
    trials = plan["trials"]
    identifiers = [row["trial_id"] for row in trials]
    if len(set(identifiers)) != len(identifiers) or not trials:
        parser.error("plan needs distinct trial identifiers")
    if any(Path(name).name != name or name in (".", "..") for name in identifiers):
        parser.error("trial identifiers must be directory names")
    if not 0 < args.stage_timeout <= 3600:
        parser.error("stage timeout must be within 0–3600 seconds")
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=False)
    harness = repository / "rust/network/tests/modem.py"
    sources = [harness, harness.with_name("paced_modem.py"), repository / "tools/test-virtual-bw500.py"]
    source_hashes = {str(path.relative_to(repository)): sha(path) for path in sources}
    index = {
        "schema": 1,
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "plan": plan,
        "plan_sha256": sha(args.plan),
        "host": {"platform": platform.platform(), "machine": platform.machine()},
        "artifacts": {name: {"path": str(getattr(args, name)), "sha256": sha(getattr(args, name))} for name in ("network", "modem", "profile")},
        "source_hashes": source_hashes,
        "concurrent_trials": 1,
        "trials": [],
    }
    save(args.output / "index.json", index)
    for trial in trials:
        if source_hashes != {str(path.relative_to(repository)): sha(path) for path in sources}:
            raise RuntimeError("harness changed after the measurement matrix started")
        name = trial["trial_id"]
        command = [sys.executable, str(harness), str(args.network), str(args.modem), str(args.profile),
                   "--paced", "--output", str(args.output / name),
                   "--payload-bytes", str(trial["payload_bytes"]), "--sender-role", trial["sender_role"],
                   "--fault", trial["fault"], "--split", trial["split"], "--trial-id", name,
                   "--timeout", str(args.stage_timeout)]
        started = time.monotonic()
        print(f"Starting {name}", flush=True)
        with (args.output / (name + ".stdout")).open("wb") as stdout, (args.output / (name + ".stderr")).open("wb") as stderr:
            process = subprocess.run(command, stdout=stdout, stderr=stderr, check=False)
        row = {**trial, "returncode": process.returncode, "elapsed_s": time.monotonic() - started,
               "result": f"{name}/result.json"}
        index["trials"].append(row)
        save(args.output / "index.json", index)
        print(f"Finished {name} with exit {process.returncode} in {row['elapsed_s']:.3f} seconds", flush=True)
    index["finished_utc"] = datetime.now(timezone.utc).isoformat()
    save(args.output / "index.json", index)
    return int(any(row["returncode"] for row in index["trials"]))


if __name__ == "__main__":
    raise SystemExit(main())
