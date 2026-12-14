"""Device-free release policy trial. Run with Python 3.8+. See bench.md."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import uuid
from contextlib import closing

# Logical fixture ticks only. These are not station timing limits.
MAX_AGE = 3
FAULTS = ("stall", "crash", "audio_loss", "cat_loss", "stale", "restart")


class Ledger:
    """Persist uncertainty BEFORE a simulated operation, independent of workers."""

    def __init__(self, directory, create=False):
        path = Path(directory) / "trial.sqlite"
        mode = "rwc" if create else "rw"
        self.db = sqlite3.connect(path.resolve().as_uri() + "?mode=" + mode, uri=True)
        self.db.execute("PRAGMA synchronous=FULL")
        if create:
            with self.db:
                self.db.execute("CREATE TABLE pending(slot INTEGER PRIMARY KEY CHECK(slot=1), "
                                "incident TEXT NOT NULL, started INTEGER NOT NULL)")

    def close(self):
        self.db.close()

    def pending(self):
        return self.db.execute("SELECT incident, started FROM pending").fetchone()

    def begin(self, tick):
        with self.db:
            self.db.execute("INSERT INTO pending VALUES(1,?,?)", (str(uuid.uuid4()), tick))

    def confirm(self, evidence, now):
        if not evidence or evidence.get("source") != "independent_fixture":
            return False
        at = evidence.get("tick")
        if (evidence.get("released") is not True or type(at) is not int
                or not 0 <= now - at <= MAX_AGE):
            return False
        with self.db:
            changed = self.db.execute("DELETE FROM pending WHERE incident=? AND started<=?",
                                      (evidence.get("incident"), at))
            return changed.rowcount == 1


def monitor(sample, now):
    for route in ("audio", "cat"):
        if not sample.get(route):
            return route + "_loss"
    if now - sample["heartbeat"] > MAX_AGE:
        return "stall"
    if not 0 <= now - sample["read_at"] <= MAX_AGE:
        return "stale"
    return "healthy"


def trial(directory, fault):
    with closing(Ledger(directory, create=True)) as ledger:
        if fault != "crash":
            ledger.begin(10)
    if fault == "crash":
        # Terminate a disposable worker without connection cleanup after commit.
        worker = subprocess.run([sys.executable, "-c",
            "from fault_trial import Ledger; import os,sys; "
            "Ledger(sys.argv[1]).begin(10); os._exit(42)", str(directory)],
            cwd=Path(__file__).resolve().parent, timeout=10)
        if worker.returncode != 42:
            raise RuntimeError("crash fixture did not run")
        detected = "crash"
    elif fault == "restart":
        detected = "restart"
    else:
        sample = dict(audio=True, cat=True, heartbeat=14, read_at=14)
        sample.update({"stall": {"heartbeat": 10}, "audio_loss": {"audio": False},
                       "cat_loss": {"cat": False}, "stale": {"read_at": 10}}[fault])
        detected = monitor(sample, 14)

    with closing(Ledger(directory)) as ledger:
        pending = ledger.pending()
        if not pending or detected != fault:
            raise RuntimeError("fault or durable inhibit missing")
        try:
            ledger.begin(14)
        except sqlite3.IntegrityError:
            pass
        else:
            raise RuntimeError("second operation admitted")
        proof = dict(source="independent_fixture", incident=pending[0], released=True, tick=14)
        invalid = [None, dict(proof, tick=9), dict(proof, tick=15),
                   dict(proof, incident="other"), dict(proof, source="worker"),
                   dict(proof, released=False)]
        if any(ledger.confirm(item, 14) for item in invalid):
            raise RuntimeError("invalid confirmation accepted")
    with closing(Ledger(directory)) as ledger:
        if ledger.pending() != pending or not ledger.confirm(proof, 14):
            raise RuntimeError("lost incident or valid confirmation rejected")
        ledger.begin(15)
        if ledger.confirm(proof, 15) or not ledger.pending():
            raise RuntimeError("confirmation replay succeeded")
    return dict(fault=fault, detected=detected, expected="inhibited", observed="inhibited",
                invalid_confirmations_rejected=len(invalid), restart_preserved=True,
                independent_fixture_confirmation_accepted=True, replay_rejected=True)


def run():
    results = []
    for fault in FAULTS:
        with tempfile.TemporaryDirectory() as directory:
            results.append(trial(directory, fault))
    return dict(evidence_kind="simulation", production_integration=False,
                physical_release_verified=False, transmit_authorized=False, results=results)


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
