"""Tests use temporary synthetic journals and never open an installed station."""
import json
from hashlib import sha256
from pathlib import Path
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import UUID

from telemetry import NAME, audit_retention, pending_name, project, publish


def utc(second):
    return f"2026-01-01T00:00:{second:02d}Z"


class Telemetry(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "journal"
        self.root.mkdir()
        self.cache = Path(temp.name) / "cache"
        self.index = 0

    def event(self, kind, data, second):
        self.index += 1
        path = self.root / f"{self.index:020d}.json"
        row = dict(version=1, profile_id="private", at=utc(second),
                   event=dict(type=kind, data=data))
        path.write_text(json.dumps(row))
        return path

    def attempt(self, n=1, end=6, sim=True):
        row = dict(attempt_id=str(UUID(int=n)), started_at=utc(1), simulated=sim,
                   outcome="active", gateway="private station", body="private mail",
                   credentials="private key", recipient="private address")
        self.event("started", {"attempt": row}, 1)
        if end is not None:
            row.update(ended_at=utc(end), outcome="failed", modem_connected=True,
                       client_transfer=False, recipient_delivered=None, cms_accepted=None,
                       release_confirmed=True, diagnostic="private diagnostic")
            return self.event("attempt", row, end)

    def view(self, now=12, keep=10, limit=5):
        return project(self.root, utc(now), keep, limit)

    def audit(self, now=12, keep=10, limit=5):
        return subprocess.run(
            [sys.executable, "-B", str(Path(__file__).with_name("telemetry.py")),
             str(self.root), "--as-of", utc(now), "--keep-seconds", str(keep),
             "--max-rows", str(limit), "--audit-retention", str(self.cache)],
            capture_output=True, timeout=10)

    def test_allowlist_separation_unknown_and_failure(self):
        self.attempt()
        self.attempt(2, 8, False)
        self.attempt(3, None)
        report = self.view()
        self.assertNotIn("private", json.dumps(report))
        self.assertNotIn(str(UUID(int=1)), json.dumps(report))
        self.assertEqual(report["unresolved_starts"], 1)
        for group in report["groups"].values():
            self.assertEqual(group["total"], 1)
            self.assertEqual(group["stages"]["cms_accepted"]["unknown"], 1)
            self.assertEqual(group["stages"]["client_transfer"]["no"], 1)
            self.assertEqual(group["stages"]["modem_connected"]["yes"], 1)

    def test_cutoff_is_exclusive_and_cap_keeps_newest(self):
        self.attempt(1, 9)
        self.attempt(2, 7)
        self.attempt(3, 2)
        report = self.view(limit=1)
        self.assertEqual((report["capped"], report["expired"]), (1, 1))
        self.assertEqual(report["rows"][0]["ended_at"], utc(9))
        self.assertEqual(report, self.view(limit=1))
        self.assertEqual(self.view(now=19)["rows"], [])

    def test_reject_duplicate_and_missing_start(self):
        self.attempt()
        self.attempt()
        with self.assertRaises(ValueError):
            self.view()
        (self.root / f"{1:020d}.json").unlink()
        with self.assertRaises(ValueError):
            self.view()

    def test_reject_ambiguous_types_and_profile_change(self):
        target = self.attempt()
        record = json.loads(target.read_text())
        for bad in (dict(record, profile_id="other"), dict(record, version=True)):
            target.write_text(json.dumps(bad))
            with self.assertRaises(ValueError):
                self.view()
        record["event"]["data"]["client_transfer"] = 1
        target.write_text(json.dumps(record))
        with self.assertRaises(ValueError):
            self.view()

    def test_future_and_invalid_policy(self):
        self.attempt()
        for args in [(5, 5, 1), (10, 0, 1), (10, 8, 0), (10, 8, 25001)]:
            with self.assertRaises(ValueError):
                self.view(*args)

    def test_reject_impossible_stage_evidence_before_retention(self):
        target = self.attempt()
        record = json.loads(target.read_text())
        original = record["event"]["data"]
        for fields in (
            dict(outcome="completed", modem_connected=False, client_transfer=True),
            dict(outcome="completed", client_transfer=None),
            dict(client_transfer=True),
            dict(outcome="release_unconfirmed", release_confirmed=True),
            dict(release_confirmed=False),
            dict(outcome="interrupted", release_confirmed=None),
        ):
            with self.subTest(fields=fields):
                record["event"]["data"] = dict(original, **fields)
                target.write_text(json.dumps(record))
                with self.assertRaises(ValueError):
                    self.view(now=19)

    def test_active_start_cannot_already_report_delivery(self):
        self.attempt(end=None)
        path = next(self.root.iterdir())
        record = json.loads(path.read_text())
        record["event"]["data"]["attempt"]["recipient_delivered"] = True
        path.write_text(json.dumps(record))
        with self.assertRaises(ValueError):
            self.view()

    def test_transfer_can_precede_a_release_failure_and_restart_is_unknown(self):
        transfer = self.attempt()
        interrupted = self.attempt(2)
        record = json.loads(transfer.read_text())
        record["event"]["data"].update(outcome="release_unconfirmed",
                                        client_transfer=True, release_confirmed=False)
        transfer.write_text(json.dumps(record))
        record = json.loads(interrupted.read_text())
        record["event"]["data"].update(outcome="interrupted", modem_connected=None,
                                        client_transfer=None, release_confirmed=None)
        interrupted.write_text(json.dumps(record))
        stages = self.view()["groups"]["simulation"]["stages"]
        self.assertEqual(stages["client_transfer"], {"yes": 1, "no": 0, "unknown": 1})
        self.assertEqual(stages["release_confirmed"], {"yes": 0, "no": 1, "unknown": 1})

    @unittest.skipUnless(os.name == "posix", "POSIX snapshot")
    def test_refresh_disk_error_expiry_and_rollback(self):
        self.attempt()
        raw = {p: p.read_bytes() for p in self.root.iterdir()}
        publish(self.cache, self.view())
        path = self.cache / NAME
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        before = path.read_bytes()
        with patch("telemetry.os.replace", side_effect=OSError("fault")):
            with self.assertRaises(OSError):
                publish(self.cache, self.view(now=17))
        self.assertEqual(path.read_bytes(), before)
        publish(self.cache, self.view(now=17))
        self.assertEqual(json.loads(path.read_text())["rows"], [])
        with self.assertRaises(ValueError):
            publish(self.cache, self.view())
        self.assertEqual({p: p.read_bytes() for p in self.root.iterdir()}, raw)

    @unittest.skipUnless(os.name == "posix", "POSIX snapshot")
    def test_unrelated_file_or_symlink_is_never_replaced(self):
        target = self.attempt()
        self.cache.mkdir(mode=0o700)
        output = self.cache / NAME
        output.write_text("{}")
        with self.assertRaises(ValueError):
            publish(self.cache, self.view())
        output.unlink()
        output.symlink_to(target)
        with self.assertRaises(ValueError):
            publish(self.cache, self.view())

    @unittest.skipUnless(os.name == "posix", "POSIX snapshot")
    def test_crash_before_replace_leaves_only_one_recoverable_snapshot(self):
        self.attempt()
        report = self.view()
        publish(self.cache, report)
        writer = """
import json, os, sys
from pathlib import Path
from telemetry import publish
os.replace = lambda *_: os._exit(19)
publish(Path(sys.argv[1]), json.load(sys.stdin))
"""
        for _ in range(2):
            result = subprocess.run([sys.executable, "-B", "-c", writer, str(self.cache)],
                                    cwd=Path(__file__).resolve().parent,
                                    input=json.dumps(report).encode(), timeout=10)
            self.assertEqual(result.returncode, 19)
            self.assertEqual(len(list(self.cache.iterdir())), 2)
            self.assertEqual(json.loads((self.cache / NAME).read_text()), report)
        publish(self.cache, self.view(now=19))
        self.assertEqual(list(self.cache.iterdir()), [self.cache / NAME])
        self.assertEqual(json.loads((self.cache / NAME).read_text())["rows"], [])

    @unittest.skipUnless(os.name == "posix", "POSIX snapshot")
    def test_collisions_and_partial_writes_are_preserved(self):
        self.attempt()
        publish(self.cache, self.view())
        target = self.cache / NAME
        before = target.read_bytes()
        conflict = self.cache / pending_name("0" * 64)
        for contents in (b"{", b"unrelated", before):
            conflict.write_bytes(contents)
            conflict.chmod(0o600)
            with self.assertRaises(ValueError):
                publish(self.cache, self.view(now=19))
            self.assertEqual(conflict.read_bytes(), contents)
            conflict.unlink()
        for link in (os.symlink, os.link):
            link(target, conflict)
            with self.assertRaises(ValueError):
                publish(self.cache, self.view(now=19))
            self.assertTrue(conflict.samefile(target))
            conflict.unlink()
        conflict.mkdir()
        with self.assertRaises(ValueError):
            publish(self.cache, self.view(now=19))
        self.assertTrue(conflict.is_dir())
        self.assertEqual(target.read_bytes(), before)

    @unittest.skipUnless(os.name == "posix", "POSIX snapshot")
    def test_cli_replay_fails_if_raw_unavailable_or_changed(self):
        record = self.attempt()
        argv = [sys.executable, "-B", str(Path(__file__).with_name("telemetry.py")),
                str(self.root), "--as-of", utc(12), "--keep-seconds", "10", "--max-rows", "3"]

        def run(mode):
            return subprocess.run(argv + [mode, str(self.cache)], capture_output=True, timeout=10)

        self.assertEqual(run("--cache").returncode, 0)
        self.assertEqual(run("--verify").returncode, 0)
        blob = (self.cache / NAME).read_bytes()
        pending = self.cache / pending_name(sha256(blob).hexdigest())
        pending.write_bytes(blob)
        pending.chmod(0o600)
        self.assertNotEqual(run("--verify").returncode, 0)
        self.assertEqual(pending.read_bytes(), blob)
        self.assertEqual(run("--cache").returncode, 0)
        self.assertFalse(pending.exists())
        record.write_text(record.read_text() + " ")
        self.assertNotEqual(run("--verify").returncode, 0)
        record.unlink()
        unavailable = run("--verify")
        self.assertNotEqual(unavailable.returncode, 0)
        self.assertIn(b"unavailable", unavailable.stderr)
        self.assertNotIn(b"private", unavailable.stderr)

    @unittest.skipUnless(os.name == "posix", "POSIX snapshot")
    def test_audit_replay_and_expiry_are_independent(self):
        self.attempt(end=6)
        self.attempt(2, 9)
        publish(self.cache, self.view())
        original = (self.cache / NAME).read_bytes()
        before = self.audit(now=15)
        self.assertEqual(before.returncode, 0)
        expected = {"schema": "linkwise/telemetry-retention-audit/v1", "replay": "matched",
                    "cached_rows": 2, "expired_rows": 0, "excess_rows": 0}
        self.assertEqual(json.loads(before.stdout), expected)
        at_boundary = self.audit(now=16)
        self.assertEqual(at_boundary.returncode, 1)
        self.assertEqual(json.loads(at_boundary.stdout), dict(expected, expired_rows=1))
        self.assertEqual((self.cache / NAME).read_bytes(), original)
        self.assertEqual(self.audit(now=11).stdout, b"")

    @unittest.skipUnless(os.name == "posix", "POSIX snapshot")
    def test_missing_source_keeps_expiry_counts_and_private_references(self):
        self.attempt(end=6)
        second = self.attempt(2, 9)
        publish(self.cache, self.view())
        path = self.cache / NAME
        original = path.read_bytes()
        self.assertIn(sha256(second.read_bytes()).hexdigest().encode(), original)
        self.root.rename(self.root.with_name("private-location"))
        result = self.audit(now=16)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, b"")
        self.assertEqual(json.loads(result.stdout), {
            "schema": "linkwise/telemetry-retention-audit/v1", "replay": "unavailable_or_invalid",
            "cached_rows": 2, "expired_rows": 1, "excess_rows": 0})
        self.assertFalse(self.root.exists())
        self.assertEqual(path.read_bytes(), original)

    @unittest.skipUnless(os.name == "posix", "POSIX snapshot")
    def test_changed_source_or_gap_never_passes_audit(self):
        target = self.attempt()
        self.attempt(2, 9)
        publish(self.cache, self.view())
        target.write_text(target.read_text() + " ")
        changed = self.audit()
        self.assertEqual(changed.returncode, 1)
        self.assertEqual(json.loads(changed.stdout)["replay"], "mismatch")
        target.unlink()
        gap = self.audit()
        self.assertEqual(gap.returncode, 1)
        self.assertEqual(json.loads(gap.stdout)["replay"], "unavailable_or_invalid")

    @unittest.skipUnless(os.name == "posix", "POSIX snapshot")
    def test_policy_change_does_not_extend_lifetime_or_double_count(self):
        for i, end in enumerate((6, 8, 9), 1):
            self.attempt(i, end)
        publish(self.cache, self.view())
        with patch("telemetry.project", side_effect=AssertionError("policy changed")):
            for now, keep in ((16, 30), (12, 6)):
                result = audit_retention(self.root, self.cache, utc(now), keep, 1)
                self.assertEqual(result["replay"], "skipped_policy_change")
                self.assertEqual((result["expired_rows"], result["excess_rows"]), (1, 1))
        self.assertEqual(self.audit(limit=6).returncode, 1)

    @unittest.skipUnless(os.name == "posix", "POSIX snapshot")
    def test_audit_rejects_cache_damage_before_reading_any_source(self):
        self.attempt()
        self.attempt(2, 8, False)
        publish(self.cache, self.view())
        path = self.cache / NAME
        original = path.read_bytes()
        pending = self.cache / pending_name(sha256(original).hexdigest())
        pending.write_bytes(original)
        pending.chmod(0o600)
        self.assertEqual(self.audit().returncode, 1)
        self.assertEqual(pending.read_bytes(), original)
        pending.unlink()
        with patch("telemetry.project", side_effect=AssertionError("invalid cache")):
            for change in (
                lambda r: r.update(keep_seconds=True),
                lambda r: r.update(capped=1),
                lambda r: r.update(expired=50000),
                lambda r: r["rows"][0].update(identity="private station"),
                lambda r: r["rows"][0].update(outcome="completed"),
                lambda r: r["rows"][0].update(ended_at=utc(2)),
                lambda r: r["rows"][0].update(record_sha256="private digest"),
                lambda r: r["rows"][0].update(record_sha256=r["rows"][1]["record_sha256"]),
                lambda r: r["rows"].reverse(),
                lambda r: r["groups"]["simulation"].update(total=True),
            ):
                data = json.loads(original)
                change(data)
                path.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    audit_retention(self.root, self.cache, utc(12), 10, 5)
        invalid = self.audit()
        self.assertEqual(invalid.returncode, 1)
        self.assertEqual(invalid.stdout, b"")
        self.assertNotIn(str(path).encode(), invalid.stderr)

    @unittest.skipUnless(os.name == "posix", "POSIX snapshot")
    def test_refresh_preserves_digest_matched_pending_file_with_foreign_fields(self):
        self.attempt()
        publish(self.cache, self.view())
        snapshot = self.cache / NAME
        before = snapshot.read_bytes()
        data = json.loads(before)
        data["rows"][0]["recipient"] = "private address"
        blob = json.dumps(data).encode()
        pending = self.cache / pending_name(sha256(blob).hexdigest())
        pending.write_bytes(blob)
        pending.chmod(0o600)
        with self.assertRaises(ValueError):
            publish(self.cache, self.view(now=17))
        self.assertEqual(pending.read_bytes(), blob)
        self.assertEqual(snapshot.read_bytes(), before)

    @unittest.skipUnless(os.name == "posix", "POSIX snapshot")
    def test_previously_excluded_rows_are_not_counted_again(self):
        for i, end in enumerate((2, 6, 9), 1):
            self.attempt(i, end)
        publish(self.cache, self.view(limit=1))
        result = self.audit(now=18, limit=1)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["cached_rows"], 1)
        publish(self.cache, self.view(now=19, limit=1))
        self.root.rename(self.root.with_name("missing"))
        empty = self.audit(now=20, limit=1)
        self.assertEqual(empty.returncode, 1)
        self.assertEqual(json.loads(empty.stdout)["cached_rows"], 0)
        self.assertEqual(json.loads(empty.stdout)["replay"], "unavailable_or_invalid")
