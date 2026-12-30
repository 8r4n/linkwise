"""Run from the repository root with python3 -B tools/capture-archive/test_checkpoint.py."""

from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch

import checkpoint


class TestCheckpoint(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.primary = self.work / "through"
        self.probe = self.work / "weakthrough"

    def test_publish_creates_and_replaces_a_private_decimal_file(self):
        for n in (0, 100, 101, 2**63 - 1):
            checkpoint.publish(self.primary, n)
            self.assertEqual(self.primary.read_bytes(), str(n).encode("ascii"))
            self.assertEqual(checkpoint.read(self.primary), n)
            if os.name == "posix":
                self.assertEqual(self.primary.stat().st_mode & 0o077, 0)
        self.assertEqual(list(self.work.iterdir()), [self.primary])

    def test_invalid_update_does_not_clobber_previous_value(self):
        checkpoint.publish(self.primary, 923)
        for bad in (-1, 2**63, 1.5, "9", None, True):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    checkpoint.publish(self.primary, bad)
                self.assertEqual(checkpoint.read(self.primary), 923)

    def test_reader_sees_old_value_until_rename_and_error_keeps_it(self):
        checkpoint.publish(self.primary, 923)

        def fail_before_rename(stage, final):
            self.assertEqual(stage.parent, self.work)
            self.assertEqual(checkpoint.read(stage), 924)
            self.assertEqual(final, self.primary)
            self.assertEqual(checkpoint.read(final), 923)
            raise OSError("simulated interruption")

        with patch.object(checkpoint.os, "replace", side_effect=fail_before_rename):
            with self.assertRaises(OSError):
                checkpoint.publish(self.primary, 924)
        self.assertEqual(checkpoint.read(self.primary), 923)
        self.assertEqual(list(self.work.iterdir()), [self.primary])

    def test_open_reader_retains_complete_old_file_across_local_rename(self):
        if os.name != "posix":
            self.skipTest("POSIX open file semantics")
        checkpoint.publish(self.primary, 999)
        with self.primary.open("rb") as old:
            checkpoint.publish(self.primary, 1000)
            self.assertEqual(old.read(), b"999")
            self.assertEqual(checkpoint.read(self.primary), 1000)

    def test_invalid_or_missing_input_on_either_side_skips_cleanup_and_recovers(self):
        for path in (self.primary, self.probe):
            for other in (self.primary, self.probe):
                checkpoint.publish(other, 923)
            path.unlink()
            self.assertIsNone(checkpoint.retire_before(self.work, 930))
            for data in (b"", b" ", b"1.5", b"-1", b"+5", b"09", b"1\n2",
                         b"\xff", b"9" * 8192, b"9223372036854775808"):
                with self.subTest(data=data[:20]):
                    path.write_bytes(data)
                    self.assertIsNone(checkpoint.retire_before(self.work, 930))
            path.unlink()
            path.mkdir()
            self.assertIsNone(checkpoint.retire_before(self.work, 930))
            path.rmdir()
            path.write_bytes(b"924\n")
            self.assertEqual(checkpoint.retire_before(self.work, 930), 840)

    def test_backlogs_and_initial_windows_remain_protected(self):
        for archived, primary, probe, limit in (
            (930, 925, 929, 840),
            (930, 22, 929, 20),
            (930, 925, 33, 31),
            (930, 0, 1, 0),
            (6, 5, 5, 0),
        ):
            checkpoint.publish(self.primary, primary)
            checkpoint.publish(self.probe, probe)
            self.assertEqual(checkpoint.retire_before(self.work, archived), limit)
        with self.assertRaises(ValueError):
            checkpoint.retire_before(self.work, -1)

    def test_unreadable_input_hint_suspends_retirement(self):
        checkpoint.publish(self.primary, 939)
        checkpoint.publish(self.probe, 939)
        with patch.object(Path, "is_file", side_effect=PermissionError):
            self.assertIsNone(checkpoint.retire_before(self.work, 930))

    def test_ahead_of_archive_requires_recorded_input(self):
        checkpoint.publish(self.primary, 935)
        checkpoint.publish(self.probe, 930)
        self.assertIsNone(checkpoint.retire_before(self.work, 930))
        (self.work / "000000935.pcm").touch()
        self.assertIsNone(checkpoint.retire_before(self.work, 930))
        (self.work / "000000930.pcm").touch()
        self.assertEqual(checkpoint.retire_before(self.work, 930), 840)


if __name__ == "__main__":
    unittest.main()
