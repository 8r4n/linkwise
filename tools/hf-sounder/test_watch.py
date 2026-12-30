import contextlib
import csv
import io
from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import unittest

import watch


class SurveyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.output = Path(tmp.name) / "report.json"
        self.files = {b: Path(tmp.name) / b for b in watch.CENTERS}
        self.start = datetime(2026, 12, 22, 23, 57)
        for band in self.files:
            self.write(band)

    def write(self, band, status="pending", gap="0.4", hours=1):
        with self.files[band].open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(watch.FIELDS)
            for hour in range(hours):
                slot = self.start + timedelta(hours=hour)
                for offset in (0, -2000, 2000):
                    values = [""] * 8
                    if not offset and status in ("partial", "complete"):
                        values = [slot.strftime(watch.UTC),
                                  (slot + timedelta(seconds=30)).strftime(watch.UTC),
                                  100, 99, gap, -100, -97, -95]
                    writer.writerow([slot.strftime(watch.UTC), status,
                                     watch.CENTERS[band] + offset] + values)

    def report(self):
        return json.loads(self.output.read_text())["bands"]

    def test_watch_restarts_and_closes_at_deadline(self):
        clock = [self.start]
        steps = []

        def advance(seconds):
            self.assertLess(len(steps), 12)
            steps.append(self.report()["40m"]["visits"][0]["quality"])
            clock[0] += timedelta(seconds=seconds)
            self.write("40m", "partial")

        watch.follow(self.files, self.output, True, lambda: clock[0], advance)
        self.assertEqual(steps, ["pending"] + ["used"] * 11)
        self.assertEqual(self.report()["20m"]["counts"]["missing"], 1)
        self.assertEqual(self.report()["40m"]["median_of_medians_dbm"], -97)
        saved = self.output.read_bytes()
        watch.follow(self.files, self.output, True, lambda: clock[0], advance)
        self.assertEqual(saved, self.output.read_bytes())

    def test_72_hour_schedule(self):
        for band in self.files:
            self.write(band, hours=72)
        end = self.start + timedelta(hours=72)
        watch.refresh(self.files, self.output, end)
        for data in self.report().values():
            self.assertEqual(data["counts"]["missing"], 72)
            self.assertIsNone(data["median_of_medians_dbm"])

    def test_exclusion_and_busy(self):
        self.write("20m", "partial", gap="1.1")
        self.write("40m", "busy")
        watch.refresh(self.files, self.output, self.start + timedelta(minutes=3))
        self.assertEqual(self.report()["20m"]["counts"]["excluded"], 1)
        self.assertEqual(self.report()["40m"]["visits"][0]["source_status"], "busy")
        self.assertEqual(self.report()["40m"]["counts"]["missing"], 1)

    def test_bad_updates_preserve_last_report(self):
        watch.refresh(self.files, self.output, self.start)
        saved = self.output.read_bytes()
        path = self.files["20m"]
        original = path.read_text()
        for bad in (original + original.splitlines()[1], original.replace("14106500","14105000"),
                    original.replace("pending", "complete", 1), original[:-12], "broken"):
            path.write_text(bad)
            with self.assertRaises(ValueError):
                watch.refresh(self.files, self.output, self.start)
            self.assertEqual(self.output.read_bytes(), saved)
        self.write("20m", hours=2)
        with self.assertRaises(ValueError):
            watch.refresh(self.files, self.output, self.start)
        self.assertEqual(self.output.read_bytes(), saved)

    def test_recover_from_missing_export_and_bound_retries(self):
        path = self.files["20m"]
        path.unlink()
        waits = []
        end = self.start + watch.WINDOW

        def recover(seconds):
            waits.append(seconds)
            self.write("20m")

        with contextlib.redirect_stderr(io.StringIO()):
            watch.follow(self.files, self.output, True, lambda: end, recover)
            self.assertEqual(waits, [10])
            path.unlink()
            with self.assertRaises(FileNotFoundError):
                watch.follow(self.files, self.output, True, lambda: end, waits.append)
            self.assertEqual(waits, [10, 10, 10])

    def test_protect_source(self):
        path = self.files["20m"]
        saved = path.read_bytes()
        with self.assertRaises(ValueError):
            watch.follow(self.files, path, False)
        self.assertEqual(saved, path.read_bytes())
