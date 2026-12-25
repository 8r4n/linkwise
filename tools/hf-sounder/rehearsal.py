"""Exercise campaign decisions against a virtual station. No device backend."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import sqlite3

from sounder import require

FAULTS = ("healthy", "busy", "no_capture", "expired", "power_limit", "lease_lost",
          "watchdog", "clock_rollback", "crash_before", "crash_after", "stuck_ptt",
          "release_verified")


class VirtualStation:
    """Model one exclusive, inhibited bench station with persistent intent."""

    def __init__(self, path):
        self.db = sqlite3.connect(path, isolation_level="IMMEDIATE")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS state (
                id INTEGER PRIMARY KEY CHECK(id=1), last_tick INTEGER, inhibit INTEGER);
            INSERT OR IGNORE INTO state VALUES(1, -1, 0);
            CREATE TABLE IF NOT EXISTS attempts (
                token TEXT PRIMARY KEY, permit TEXT UNIQUE, tick INTEGER,
                duration INTEGER, phase TEXT);
        """)
        with self.db:
            # A crash at any point after claiming a permit prevents resubmission.
            self.db.execute("UPDATE state SET inhibit=1 WHERE EXISTS "
                            "(SELECT 1 FROM attempts WHERE phase IN ('intent','virtual_active'))")

    def request(self, tick, token, band, permit, state, fault="healthy"):
        if band != "virtual_load":
            return "policy_denied"
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            last, inhibit = self.db.execute("SELECT last_tick, inhibit FROM state").fetchone()
            if inhibit:
                return "inhibited"
            if tick < last:
                return "clock_rollback"
            self.db.execute("UPDATE state SET last_tick=?", (tick,))
            if not (permit["token"] == token and permit["profile"] == state["profile"]
                    and permit["issued"] <= tick < tick + state["seconds"] <= permit["expiry"]
                    and 0 < state["watts"] <= permit["max_watts"]
                    and 0 < state["seconds"] <= 20):
                return "grant_denied"
            if not all(state[k] is True for k in ("lease", "watchdog", "clear", "receiver")):
                return "not_ready"
            used, until = self.db.execute(
                "SELECT coalesce(sum(duration),0),coalesce(max(tick+duration),-1) "
                "FROM attempts WHERE tick+duration>?", (tick - 3600,)).fetchone()
            if used + state["seconds"] > 60 or tick < until:
                return "budget_denied"
            try:
                self.db.execute("INSERT INTO attempts VALUES(?,?,?,?, 'intent')",
                                (token, permit["id"], tick, state["seconds"]))
            except sqlite3.IntegrityError:
                return "duplicate"

        if fault == "crash_before":
            return fault
        with self.db:
            self.db.execute("UPDATE attempts SET phase='virtual_active' WHERE token=?", (token,))
        if fault == "crash_after":
            return fault
        with self.db:
            if fault == "stuck_ptt":
                self.db.execute("UPDATE state SET inhibit=1")
                phase = "uncertain_release"
            elif fault in ("lease_lost", "watchdog"):
                phase = "aborted_and_released"
            else:
                phase = "released"
            self.db.execute("UPDATE attempts SET phase=? WHERE token=?", (phase, token))
        return phase

    def verify_release(self, independent_rx):
        if independent_rx is not True:
            return
        with self.db:
            self.db.execute("UPDATE attempts SET phase='reconciled' "
                            "WHERE phase IN ('intent','virtual_active')")
            self.db.execute("UPDATE state SET inhibit=0")


def exercise(path):
    require(not path.exists(), "use a new rehearsal database")
    counts = Counter()
    station = VirtualStation(path)
    try:
        for hour in range(72):
            tick = hour * 3600
            fault = FAULTS[hour % len(FAULTS)]
            token = f"V{hour:08d}"
            permit = dict(id=token, token=token, profile="fixture", max_watts=5,
                          expiry=tick if fault == "expired" else tick + 20, issued=tick)
            state = dict(profile="fixture", watts=6 if fault == "power_limit" else 5,
                         seconds=6, lease=True, watchdog=True,
                         clear=fault != "busy", receiver=fault != "no_capture")
            for band in ("20m", "40m", "80m"):
                require(station.request(tick, token, band, permit, state) == "policy_denied",
                        "disallowed band request")
                counts["policy_denied"] += 1
            if fault == "clock_rollback":
                tick -= 3601
            result = station.request(tick, token, "virtual_load", permit, state, fault)
            expected = {"busy": "not_ready", "no_capture": "not_ready",
                        "expired": "grant_denied", "power_limit": "grant_denied",
                        "lease_lost": "aborted_and_released", "watchdog": "aborted_and_released",
                        "clock_rollback": "clock_rollback", "stuck_ptt": "uncertain_release",
                        "healthy": "released", "release_verified": "released"}
            require(result == expected.get(fault, fault), "unexpected virtual station decision")
            counts[result] += 1
            station.db.close()
            station = VirtualStation(path)
            if result in ("crash_before", "crash_after", "uncertain_release"):
                station.verify_release(False)
                require(station.request(tick, token, "virtual_load", permit, state) == "inhibited",
                        "lost inhibit on restart")
                counts["inhibited_restart"] += 1
                station.verify_release(True)
            if result in ("released", "crash_before", "crash_after",
                          "aborted_and_released", "uncertain_release"):
                again = station.request(tick + 8, token, "virtual_load", permit, state)
                require(again == "duplicate", "permit reused")
                counts["duplicate_denied"] += 1
        return dict(kind="synthetic", hours=72, counts=dict(counts))
    finally:
        station.db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    print(json.dumps(exercise(args.database), indent=2))
