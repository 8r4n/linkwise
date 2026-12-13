#!/usr/bin/env python3
"""Exercise calibration split isolation, component errors and zero capacities.

Run with Python 3.9+ from any directory. Inputs here are synthetic arithmetic
fixtures and are never included in the measured qualification report.
"""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


path = Path(__file__).with_name("analyze-network-calibration.py")
spec = importlib.util.spec_from_file_location("calibration", path)
calibration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(calibration)


def trial(role, split, size, extra=0):
    intercept, slope = (1, 0.1) if role == "caller" else (2, 0.2)
    row = {
        "trial_id": f"{role}-{split}-{size}", "sender_role": role,
        "split": split, "fault": "clean", "outcome": "pass", "payload_bytes": size,
        "setup_s": 2, "transfer_s": intercept + slope * size + extra,
        "receipt_s": 3, "teardown_s": 4, "session_overhead_s": 0,
    }
    row["contact_total_s"] = sum(row[field] for field in calibration.COMPONENTS)
    return row


class CalibrationTests(unittest.TestCase):
    def test_loader_requires_every_declared_case_and_counts_overlap_from_events(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = root / "network"
            binary.write_bytes(b"synthetic input validation fixture")
            events = [
                {"kind": "setup_requested"},
                {"kind": "transfer_started", "label": "payload"},
                {"kind": "transfer_started", "label": "receipt"},
                {"kind": "waveform_start", "attempt": "initial", "direction": "A-B",
                 "start_s": 0, "scheduled_delivery_s": 2},
                {"kind": "waveform_start", "attempt": "initial", "direction": "B-A",
                 "start_s": 1, "scheduled_delivery_s": 3},
                {"kind": "waveform_delivered", "duration_s": 2, "pacing_late_s": 0.01},
                {"kind": "waveform_delivered", "duration_s": 2, "pacing_late_s": 0.02},
            ]
            for role in calibration.ROLES:
                for split, fault, sizes in [("train", "clean", [32, 128]),
                                            ("heldout", "clean", [64, 256]),
                                            ("heldout", "lost_sync", [64])]:
                    for size in sizes:
                        row = trial(role, split, size)
                        row.update({"trial_id": f"{role}-{split}-{fault}-{size}", "fault": fault,
                                    "exact_payload": True, "exact_receipt": True,
                                    "network_sha256": calibration.digest(binary),
                                    "modem_sha256": "0" * 64, "profile_sha256": "1" * 64,
                                    "harness_sha256": "2" * 64, "helper_sha256": "3" * 64,
                                    "paced": True, "sample_rate_hz": 48000,
                                    "waveform_events": "events.jsonl", "simultaneous_virtual_output_s": 1})
                        folder = root / row["trial_id"]
                        folder.mkdir()
                        (folder / "result.json").write_text(json.dumps(row))
                        (folder / "events.jsonl").write_text("".join(json.dumps(event) + "\n" for event in events))
            rows, _, pacing = calibration.load_trials(root, binary)
            self.assertEqual(len(rows), 10)
            self.assertEqual(pacing[0]["overlap_pairs"], 1)
            self.assertEqual(pacing[0]["simultaneous_virtual_output_s"], 1)
            self.assertEqual(pacing[0]["payload_attempts_observed"], 1)
            self.assertEqual(pacing[0]["receipt_attempts_observed"], 1)
            (root / "responder-heldout-lost_sync-64" / "result.json").unlink()
            with self.assertRaisesRegex(ValueError, "missing prespecified matrix cases"):
                calibration.load_trials(root, binary)

    def test_heldout_timing_cannot_change_the_training_model(self):
        rows = [trial(role, "train", size) for role in calibration.ROLES for size in (32, 128)]
        rows += [trial(role, "heldout", size, 20) for role in calibration.ROLES for size in (64, 256)]
        model, predictions = calibration.fit_and_validate(rows)
        self.assertAlmostEqual(model["caller"]["transfer_seconds_per_payload_byte"], 0.1)
        self.assertAlmostEqual(model["responder"]["transfer_seconds_per_payload_byte"], 0.2)
        for prediction in predictions:
            self.assertAlmostEqual(prediction["total_error_s"], -20)
        changed = [dict(row) for row in rows]
        for row in changed:
            if row["split"] == "heldout":
                row["transfer_s"] += 1000
                row["contact_total_s"] += 1000
        second, _ = calibration.fit_and_validate(changed)
        self.assertEqual(model, second)

    def test_failures_stay_visible_and_do_not_fit(self):
        rows = [trial(role, "train", size) for role in calibration.ROLES for size in (32, 128)]
        rows += [trial(role, "heldout", size) for role in calibration.ROLES for size in (64, 256)]
        failed = trial("caller", "heldout", 64)
        failed.update({"outcome": "fail", "trial_id": "failed-try", "transfer_s": None})
        rows.append(failed)
        _, predictions = calibration.fit_and_validate(rows)
        failure = next(row for row in predictions if row["trial_id"] == "failed-try")
        self.assertEqual(failure["outcome"], "fail")
        self.assertIn("prediction_error_unavailable", failure)
        self.assertNotIn("total_error_s", failure)

    def test_capacity_uses_the_slower_role_and_prespecified_payload_ceiling(self):
        rows = [trial(role, "train", size) for role in calibration.ROLES for size in (32, 128)]
        rows += [trial(role, "heldout", size) for role in calibration.ROLES for size in (64, 256)]
        model, _ = calibration.fit_and_validate(rows)
        capacity, roles = calibration.capacity(model, 60)
        self.assertEqual(capacity, 245)
        self.assertEqual(capacity, min(roles.values()))
        self.assertEqual(calibration.capacity(model, 60, "relay_hop")[0], 256)
        self.assertEqual(calibration.capacity(model, 1)[0], 0)
        self.assertEqual(calibration.capacity(model, 1000)[0], 256)


if __name__ == "__main__":
    unittest.main()
