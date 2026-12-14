#!/usr/bin/env python3
"""Run the Rocky lifecycle guards in private fixtures, without RPM or host services."""

from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SPEC = HERE.parents[1] / "packaging/linkwise-modem.spec"
ACCOUNT = "linkwise-mail:x:951:952:Mail service:/var/lib/linkwise-mail:/sbin/nologin"
GROUP = "linkwise-mail:x:952:"


class Sandbox(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)


class PackageGuards(Sandbox):
    def pre(self, count, account=ACCOUNT, group=GROUP, failure=2, owner="951:952"):
        # Exercise the real shell body with no host programs on PATH.
        script = SPEC.read_text().split("\n%pre\n", 1)[1].split("\n%endif", 1)[0]
        script = script.replace("%%", "%").replace("mail_state=/var/lib/linkwise-mail", "mail_state=./mail-state")
        mocks = """
getent() {
    case "$1:$2" in
        passwd:linkwise-mail) row=$ACCOUNT ;;
        group:linkwise-mail) row=$GROUP ;;
        *) return 1 ;;
    esac
    [ -n "$row" ] || return "$FAILURE"
    echo "$row"
}
groupadd() { echo groupadd; GROUP=$NEW_GROUP; }
useradd() { echo useradd; ACCOUNT=$NEW_USER; }
stat() { [ "$2" = "%u:%g" ] && echo "$OWNER"; }
"""
        return subprocess.run(
            ["/bin/sh", "-c", mocks + script, "pre", str(count)],
            cwd=self.root, capture_output=True, text=True,
            env={"PATH": str(self.root), "ACCOUNT": account, "GROUP": group,
                 "OWNER": owner, "FAILURE": str(failure), "NEW_GROUP": GROUP, "NEW_USER": ACCOUNT},
        )

    def test_first_install_creates_identity_once(self):
        result = self.pre(1, "", "")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["groupadd", "useradd"])

    def test_upgrade_reuses_both_supported_nologin_paths(self):
        for account in [ACCOUNT, ACCOUNT.replace("/sbin/", "/usr/sbin/")]:
            result = self.pre(2, account)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "")

    def test_upgrade_cannot_recreate_or_adopt_bad_identities(self):
        for account, group in [
            ("", ""), ("", GROUP), (ACCOUNT, ""), (ACCOUNT.replace(":951:", ":0:"), GROUP),
            (ACCOUNT, "linkwise-mail:x:0:"), (ACCOUNT.replace(":952:", ":12:"), GROUP),
            (ACCOUNT.replace("/sbin/nologin", "/bin/bash"), GROUP),
            (ACCOUNT.replace("/var/lib/linkwise-mail", "/home/user"), GROUP),
        ]:
            with self.subTest(account=account, group=group):
                result = self.pre(2, account, group)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")

    def test_existing_mailbox_requires_original_ownership(self):
        state = self.root / "mail-state"
        state.mkdir()
        self.assertEqual(self.pre(2).returncode, 0)
        self.assertNotEqual(self.pre(2, owner="951:953").returncode, 0)
        result = self.pre(1, "", "")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        state.rmdir()
        state.symlink_to("missing")
        self.assertNotEqual(self.pre(2).returncode, 0)

    def test_lookup_failure_is_not_absence(self):
        result = self.pre(1, "", "", failure=1)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")

    def preflight(self, installed="", status=0, check_only=True):
        # Stop before the first platform command even if a guard regresses.
        script = (HERE / "deploy-linkwise.sh").read_text().split('test "$(getenforce)"', 1)[0]
        script = script.replace("/etc/", "./etc/").replace("/var/", "./var/")
        mock = 'rpm() { echo "$INSTALLED"; return "$STATUS"; }\n'
        return subprocess.run(
            ["/bin/bash", "-c", mock + script, "deploy", "--check-clean" if check_only else "."],
            cwd=self.root, capture_output=True, text=True,
            env={"PATH": str(self.root), "INSTALLED": installed, "STATUS": str(status)},
        )

    def test_assessment_requires_clean_guest_and_working_package_query(self):
        self.assertEqual(self.preflight().returncode, 0)
        self.assertNotEqual(self.preflight("linkwise-modem").returncode, 0)
        self.assertNotEqual(self.preflight(status=1).returncode, 0)
        native = self.root / "etc/linkwise"
        native.mkdir(parents=True)
        config = native / "station.json"
        config.write_text("saved")
        self.assertNotEqual(self.preflight().returncode, 0)
        self.assertEqual(config.read_text(), "saved")

    def test_assessment_rejects_dangling_loopback_link_and_ambiguous_packages(self):
        self.assertNotEqual(self.preflight(check_only=False).returncode, 0)
        (self.root / "one.rpm").touch()
        self.assertEqual(self.preflight(check_only=False).returncode, 0)
        (self.root / "two.rpm").touch()
        self.assertNotEqual(self.preflight(check_only=False).returncode, 0)
        (self.root / "two.rpm").unlink()
        (self.root / "one.rpm").rename(self.root / "artifact")
        (self.root / "one.rpm").symlink_to("artifact")
        self.assertNotEqual(self.preflight(check_only=False).returncode, 0)
        module = self.root / "etc/modules-load.d/linkwise-loopback.conf"
        module.parent.mkdir(parents=True)
        module.symlink_to("missing")
        self.assertNotEqual(self.preflight().returncode, 0)


class OfflineRecovery(Sandbox):
    profile = "/srv/station/profile.json"
    journal = "srv/station/journal"

    def setUp(self):
        super().setUp()
        self.before = self.root / "before"
        self.after = self.root / "after"
        (self.before / "etc/linkwise").mkdir(parents=True)
        (self.before / self.journal).mkdir(parents=True)
        (self.before / "etc/passwd").write_text(ACCOUNT + "\n")
        (self.before / "etc/group").write_text(GROUP + "\n")
        (self.before / "etc/linkwise/station.json").write_text('{"version":1,"callsign":"FIXTURE"}')
        (self.before / self.profile[1:]).write_text('{"version":1,"journal_dir":"journal"}')
        self.record(self.before, 1)
        self.record(self.before, 2)
        shutil.copytree(self.before, self.after)

    def record(self, root, number, **changes):
        path = root / self.journal / f"{number:020}.json"
        row = {"version": 1, "profile_id": "local", "at": "2026-12-14T00:00:00Z",
               "event": {"type": "collection", "data": {"error": "fixture-private"}}}
        row.update(changes)
        path.write_text(json.dumps(row))

    def check(self, allowed, after=None):
        result = subprocess.run(
            [sys.executable, HERE / "check-recovery.py", self.before, after or self.after,
             "--profile", self.profile], capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0 if allowed else 1, result.stderr)
        for private in ("fixture-private", "FIXTURE", "951", "952", str(self.root)):
            self.assertNotIn(private, result.stdout + result.stderr)
        return result.stdout

    def test_exact_state_or_contiguous_append(self):
        self.assertIn("retained 2, appended 0", self.check(True))
        self.record(self.after, 3)
        self.assertIn("retained 2, appended 1", self.check(True))

    def test_appended_journal_variants_and_timestamp_formats(self):
        uid = "019eac73-1f67-40de-a100-2238547f9d37"
        at = "2026-12-14T01:02:03.123456789Z"
        preparation = {"id": uid, "ranking_id": uid, "channel_id": "fixture-private"}
        attempt = {"attempt_id": uid, "ranking_id": uid, "channel_id": "test",
                   "gateway": "test", "inventory_snapshot_id": "test", "state_revision": 1,
                   "started_at": at, "outcome": "active", "simulated": True, "scenario_id": "test"}
        for number, (tag, data) in enumerate([
            ("inventory", {"id": "test", "retrieved_at": at, "data": {
                "version": 1, "source": "test", "as_of": at, "complete": True, "channels": []}}),
            ("collection", {"snapshot_id": "test", "error": None}),
            ("ranking", {"id": uid, "evaluated_at": at, "method": "test",
                         "decision": {"action": "no_route"}, "entries": []}),
            ("preparing", preparation),
            ("prepared", dict(preparation, state_revision=1)),
            ("authorized", {"id": uid, "prepared_id": uid}),
            ("started", {"prepared_id": uid, "grant_id": uid, "attempt": attempt}),
            ("attempt", dict(attempt, ended_at=at, outcome="interrupted")),
        ], 3):
            self.record(self.after, number, at=at, event={"type": tag, "data": data})
        self.record(self.after, 11, at="2026-12-14T01:02:03.1-08:00",
                    event={"type": "released_on_restart"})
        self.assertIn("retained 2, appended 9", self.check(True))

    def test_timestamp_clock_and_calendar_boundaries(self):
        self.record(self.after, 3, at="2000-02-29T00:00:00-08:00")
        self.record(self.after, 4, at="2024-02-29T23:59:59.999999999Z")
        self.assertIn("retained 2, appended 2", self.check(True))
        for at in ["2100-02-29T00:00:00Z", "2026-04-31T00:00:00Z",
                   "2026-12-14T24:00:00.000+00:00", "2026-12-14T23:60:00Z",
                   "2026-12-14T00:00:00+24:00"]:
            with self.subTest(at=at):
                self.record(self.after, 5, at=at)
                self.check(False)

    def test_malformed_appended_timestamp_fails_even_with_valid_event(self):
        for at in [None, 1, "not-a-timestamp", "2026-02-29T00:00:00Z", "2026-12-14",
                   "2026-12-14T00:00:00", "2026-12-14T24:00:00Z", "2026-12-14T01:02:03+01:60"]:
            with self.subTest(at=at):
                self.record(self.after, 3, at=at)
                self.check(False)

    def test_invalid_appended_event_fails_even_with_valid_timestamp(self):
        for event in [None, False, "fixture-private", [], {}, {"type": []},
                      {"type": "unknown", "data": {}}, {"type": "collection"},
                      {"type": "collection", "data": None}, {"type": "collection", "data": []},
                      {"type": "collection", "data": {"error": 1}},
                      {"type": "released_on_restart", "data": {}},
                      {"type": "attempt", "data": {}},
                      {"type": "authorized", "data": {"id": "fixture-private", "prepared_id": "x"}}]:
            with self.subTest(event=event):
                self.record(self.after, 3, event=event)
                self.check(False)

    def test_changed_identity_config_or_profile_fails(self):
        for name, old, new in [("etc/passwd", "951", "954"), ("etc/group", "952", "955"),
                               ("etc/linkwise/station.json", "FIXTURE", "DIFFERENT"),
                               (self.profile[1:], '"version"', ' "version"')]:
            with self.subTest(name=name):
                path = self.after / name
                saved = path.read_text()
                path.write_text(saved.replace(old, new))
                self.check(False)
                path.write_text(saved)

    def test_truncation_rewrite_gap_and_corrupt_append_fail(self):
        (self.after / self.journal / f"{2:020}.json").unlink()
        self.check(False)
        self.record(self.after, 2, event={"type": "released_on_restart"})
        self.check(False)
        self.record(self.after, 2)
        self.record(self.after, 4)
        self.check(False)
        (self.after / self.journal / f"{3:020}.json").write_text("{")
        self.check(False)

    def test_mode_drift_and_symlink_substitution_fail(self):
        config = self.after / "etc/linkwise/station.json"
        config.chmod(config.stat().st_mode ^ 0o020)
        self.check(False)
        config.unlink()
        config.symlink_to(self.before / "etc/linkwise/station.json")
        self.check(False)

    def test_absolute_journal_location_and_ambiguous_paths(self):
        for root in (self.before, self.after):
            (root / self.profile[1:]).write_text('{"version":1,"journal_dir":"/srv/station/journal"}')
        self.check(True)
        for value in ['"../station/journal"', '"journal","journal_dir":"journal"']:
            for root in (self.before, self.after):
                (root / self.profile[1:]).write_text('{"version":1,"journal_dir":' + value + '}')
            self.check(False)

    def test_comparing_snapshot_to_itself_fails(self):
        self.check(False, self.before)


if __name__ == "__main__":
    unittest.main()
