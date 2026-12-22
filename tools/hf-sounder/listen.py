"""Opt-in, bounded Kiwi receiver sessions using the repository capture launcher."""
import argparse
from datetime import datetime, timedelta
import fcntl
import os
from pathlib import Path
import re
import signal
import subprocess
import time

from audit_stream import recorded_blocks
from sounder import FAULTS, UTC, digest, load_json, require, save, schedule, stamp

LAUNCHER = Path(__file__).resolve().parents[2] / "docs/testing/procedures/capture-audio.sh"
LEAD = timedelta(seconds=50)
BUDGET = 155  # 120 s recording plus startup and termination allowance


def record(env, timeout):
    # A separate group lets an outer timeout also release the nested recorder.
    proc = subprocess.Popen(["/bin/sh", str(LAUNCHER)], env=env, start_new_session=True)
    try:
        return proc.wait(timeout=timeout)
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()


def eligible(plan, config):
    require(plan["kind"] == "field", "only a field plan can request a receiver")
    slots = schedule(plan)
    node = config["receiver"]
    require(config["authorized"] is True and config["agreement_id"].strip(),
            "explicit capture agreement required")
    require(re.fullmatch("R[0-9]{2}", node) and
            re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9.-]*", config["host"]) and
            type(config["port"]) is int and 0 < config["port"] < 65536 and
            type(config["gain_db"]) is int and -100 <= config["gain_db"] <= 100,
            "invalid receiver configuration")
    require(Path(config["client"]).is_absolute() and Path(config["python"]).is_absolute(),
            "use absolute client and interpreter paths")
    selected = [s for s in slots if node in s["receivers"]]
    require(selected and len(selected) <= config["max_visits"], "receiver visit limit")
    previous = stamp(config["from_utc"])
    for slot in selected:
        start = stamp(slot["utc"]) - LEAD
        finish = start + timedelta(seconds=BUDGET + 2)
        require(slot["center_hz"] in config["centers_hz"] and previous <= start and
                finish <= stamp(config["until_utc"]), "unauthorized or overlapping visit")
        previous = finish
    return selected


def listen(root, config, clock=datetime.utcnow, sleep=time.sleep, launch=record):
    plan = load_json(root / "plan.json")
    slots = eligible(plan, config)
    node = config["receiver"]
    journal = root / "listening" / node
    journal.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    with (journal / "lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for slot in slots:
            marker = journal / (slot["token"] + ".json")
            if marker.exists():
                continue
            due = stamp(slot["utc"]) - LEAD
            while clock() < due:
                require(time.monotonic() - started < 73 * 3600, "clock stalled")
                sleep(max(0., min(15., (due - clock()).total_seconds())))
            require(load_json(root / "plan.json") == plan, "plan changed")
            now = clock()
            status = dict(slot=slot, receiver=node, attempted=now.strftime(UTC),
                          agreement=config["agreement_id"], host=config["host"])
            if not 0 <= (now - due).total_seconds() <= 2:
                save(marker, dict(status, state="missed"))
                continue
            visit = root / "visits" / slot["token"]
            env = dict(os.environ, KIWI_RUN_DIR=str(visit.resolve()), KIWI_NODE_ID=node,
                       KIWI_PY=config["python"], KIWI_CLIENT_DIR=config["client"],
                       KIWI_HOST=config["host"], KIWI_PORT=str(config["port"]),
                       KIWI_RF_KHZ=str((slot["center_hz"] - 1500) / 1000),
                       KIWI_LOW_HZ="1000", KIWI_HIGH_HZ="2000",
                       KIWI_GAIN_DB=str(config["gain_db"]), KIWI_CAPTURE_S="120")
            # Persist before receiver acquisition. A crash consumes this slot.
            save(marker, dict(status, state="claimed"))
            try:
                rc = launch(env, BUDGET)
                directory = visit / node
                sources = list((directory / "original").glob("*.wav"))
                require(rc == 0 and len(sources) == 1, "recorder failed or ambiguous output")
                audio = sources[0]
                data = audio.read_bytes()
                blocks = recorded_blocks(data, (directory / "capture.log").read_bytes())
                require(119 * 12000 <= blocks["samples"] <= 121 * 12000,
                        "unexpected capture duration")
                status["blocks"] = blocks
                os.link(audio, directory / "audio.wav")
                status.update(state="recorded", sha256=digest(data))
            except FAULTS as exc:
                status.update(state="failed", reason=str(exc))
            save(marker, status)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        listen(args.root, load_json(args.config))
    except FAULTS as error:
        parser.error(str(error))
