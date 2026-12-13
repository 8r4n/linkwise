"""Local contract/fault tests only. Every WAV here is generated, never off-air."""

import copy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest import mock
import wave
import math

import occupancy


class OccupancyQualificationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.at = datetime(2026, 12, 13, 23, 0, tzinfo=timezone.utc)
        self.context = {
            "receiver_id": "fixture-receiver", "route_id": "fixture-input",
            "frequency_hz": 7100000, "mode": "USB", "passband_hz": 2400,
            "gain_profile": "fixture-fixed-gain",
        }
        self.profile = {
            "profile_id": "generated-contract-fixtures-v1", "estimator": occupancy.VERSION,
            "sample_rate_hz": 48000, "channels": 2, "channel": 0,
            "silence_floor_dbfs": -100, "clear_below_dbfs": -50,
            "busy_above_dbfs": -30, "min_duration_ms": 500,
            "max_age_ms": 5000, "duration_tolerance_ms": 1,
            "expected_context": self.context,
            "clear_assessment_supported": True,
            "clear_support_basis": "controlled generated input oracle; not physical RF",
        }

    def wav(self, name, amplitude=0.2, mode="tone", frames=48000, sample_width=2):
        samples = []
        for index in range(frames):
            value = round(amplitude * 32767 * math.sin(2 * math.pi * 1000 * index / 48000))
            if mode == "silence":
                value = 0
            elif mode == "flatline":
                value = 1000
            elif mode == "dc":
                value = 10000 + round(10 * math.sin(index))
            elif mode == "clip" and index == 123:
                value = 32767
            samples.extend((value, 0))  # Channel 1 intentionally silent.
        path = self.root / name
        with wave.open(str(path), "wb") as output:
            output.setparams((2, sample_width, 48000, 0, "NONE", "not compressed"))
            output.writeframes(struct.pack("<{}h".format(len(samples)), *samples))
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def row(self, identity="capture-a", amplitude=0.2, label="busy", mode="tone", kind="synthetic_fixture"):
        name = identity + ".wav"
        digest = self.wav(name, amplitude=amplitude, mode=mode)
        return {
            "capture_id": identity, "evidence_kind": kind, "wav": name, "sha256": digest,
            "capture": {
                "started_at_utc": occupancy.utc_text(self.at - timedelta(seconds=2)),
                "ended_at_utc": occupancy.utc_text(self.at - timedelta(seconds=1)),
                "continuous": True, "receive_path_verified": True,
                "gain_verified": True, "squelch_open": True, "muted": False,
                "source_status": "connected", "context_status": "verified",
                "context": copy.deepcopy(self.context),
            },
            "label": {"value": label, "independent_of_estimator": True,
                      "method": "independent_receive_review" if kind == "physical_receive" else "controlled_fixture_oracle",
                      "basis": "generated contract-test oracle; no physical capture"},
        }

    def evaluate(self, rows, profile=None):
        manifest = {"schema_version": 1, "profile": profile or self.profile, "captures": rows}
        path = self.root / "manifest.json"
        path.write_text(json.dumps(manifest))
        return occupancy.evaluate_manifest(path, self.at)

    def test_controlled_busy_clear_and_ambiguous_inputs(self):
        rows = [self.row(), self.row("quiet", 0.001, "clear"),
                self.row("ambiguous", 0.02, "unknown")]
        report = self.evaluate(rows)
        self.assertEqual([r["state"] for r in report["results"]], ["busy", "clear", "unknown"])
        self.assertEqual([r["channel_clear"] for r in report["results"]], [False, True, False])
        summary = report["by_evidence_kind"]["synthetic_fixture"]
        self.assertEqual(summary["prediction_counts"], {"busy": 1, "clear": 1, "unknown": 1})
        self.assertEqual(summary["rejected_capture_count"], 0)
        self.assertFalse(report["transmit_authorized"])
        self.assertFalse(report["production_integration"])

    def test_labels_do_not_drive_predictions_and_false_clear_is_counted(self):
        quiet = self.row("quiet", 0.001, "clear")
        first = self.evaluate([quiet])["results"][0]
        quiet["label"]["value"] = "busy"  # Independent truth can contradict an estimator.
        report = self.evaluate([quiet])
        self.assertEqual(first["state"], report["results"][0]["state"])
        self.assertEqual(report["by_evidence_kind"]["synthetic_fixture"]["false_clear_count"], 1)
        self.assertEqual(report["by_evidence_kind"]["synthetic_fixture"]["known_label_error_count"], 1)

    def test_physical_and_synthetic_denominators_never_merge(self):
        # The "physical" row here tests routing/schema only; both WAVs are generated.
        report = self.evaluate([self.row(), self.row("schema-physical", kind="physical_receive")])
        self.assertEqual(report["by_evidence_kind"]["physical_receive"]["captures"], 1)
        self.assertEqual(report["by_evidence_kind"]["synthetic_fixture"]["captures"], 1)

    def test_unqualified_quiet_audio_never_means_clear(self):
        profile = copy.deepcopy(self.profile)
        profile["clear_assessment_supported"] = False
        profile["clear_support_basis"] = None
        result = self.evaluate([self.row("quiet", 0.001, "clear")], profile)["results"][0]
        self.assertEqual(result["state"], "unknown")
        self.assertFalse(result["channel_clear"])
        self.assertTrue(result["capture_valid"])
        self.assertIn("clear_assessment_not_qualified", result["reasons"])

    def test_stale_boundary_future_and_bad_clock_fail_closed(self):
        row = self.row("quiet", 0.001, "clear")
        row["capture"]["ended_at_utc"] = occupancy.utc_text(self.at - timedelta(seconds=5))
        row["capture"]["started_at_utc"] = occupancy.utc_text(self.at - timedelta(seconds=6))
        self.assertTrue(self.evaluate([row])["results"][0]["channel_clear"])
        row["capture"]["ended_at_utc"] = occupancy.utc_text(self.at - timedelta(seconds=5, milliseconds=1))
        row["capture"]["started_at_utc"] = occupancy.utc_text(self.at - timedelta(seconds=6, milliseconds=1))
        stale = self.evaluate([row])["results"][0]
        self.assertEqual(stale["observation_age_ms"], 5001)
        self.assertFalse(stale["channel_clear"])
        self.assertIn("observation_stale", stale["reasons"])
        row["capture"]["ended_at_utc"] = occupancy.utc_text(self.at + timedelta(seconds=1))
        self.assertIn("observation_in_future", self.evaluate([row])["results"][0]["reasons"])
        row["capture"]["ended_at_utc"] = "2026-12-13T23:00:00"  # No time zone.
        self.assertIn("capture_timestamp_invalid", self.evaluate([row])["results"][0]["reasons"])

    def test_disconnect_missing_support_context_and_gain_faults(self):
        mutations = [
            ("source_status", "disconnected"), ("continuous", False),
            ("context_status", "unsupported"), ("context_status", "stale"),
            ("receive_path_verified", False), ("gain_verified", False),
            ("squelch_open", False), ("muted", True),
        ]
        original = self.row("quiet", 0.001, "clear")
        for key, value in mutations:
            with self.subTest(key=key, value=value):
                row = copy.deepcopy(original)
                row["capture"][key] = value
                result = self.evaluate([row])["results"][0]
                self.assertEqual(result["state"], "unknown")
                self.assertFalse(result["channel_clear"])
                self.assertFalse(result["capture_valid"])
        for key, value in (("route_id", "wrong-input"), ("mode", "LSB"),
                           ("frequency_hz", 7200000), ("gain_profile", "changed-gain")):
            row = copy.deepcopy(original)
            row["capture"]["context"][key] = value
            self.assertIn("context_mismatch", self.evaluate([row])["results"][0]["reasons"])

    def test_silence_flatline_dc_clipping_and_wrong_selected_channel(self):
        for mode in ("silence", "flatline", "dc", "clip"):
            with self.subTest(mode=mode):
                result = self.evaluate([self.row(mode, mode=mode)])["results"][0]
                self.assertFalse(result["capture_valid"])
                self.assertEqual(result["state"], "unknown")
                self.assertFalse(result["channel_clear"])
        profile = copy.deepcopy(self.profile)
        profile["channel"] = 1
        result = self.evaluate([self.row()], profile)["results"][0]
        self.assertIn("wav_silent_or_flatline", result["reasons"])

    def test_missing_changed_truncated_empty_and_wrong_format_wav(self):
        row = self.row()
        path = self.root / row["wav"]
        data = path.read_bytes()
        path.unlink()
        self.assertIn("wav_missing", self.evaluate([row])["results"][0]["reasons"])
        path.write_bytes(data[:-100])
        self.assertIn("wav_hash_mismatch", self.evaluate([row])["results"][0]["reasons"])
        row["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertIn("wav_truncated", self.evaluate([row])["results"][0]["reasons"])
        row["sha256"] = self.wav(row["wav"], frames=0)
        self.assertIn("wav_empty_or_too_short", self.evaluate([row])["results"][0]["reasons"])
        row["sha256"] = self.wav(row["wav"], sample_width=1)
        self.assertIn("wav_format_mismatch", self.evaluate([row])["results"][0]["reasons"])

    def test_gap_and_duration_mismatch_reject_quiet_capture(self):
        row = self.row("quiet", 0.001, "clear")
        row["capture"]["started_at_utc"] = occupancy.utc_text(self.at - timedelta(seconds=3))
        result = self.evaluate([row])["results"][0]
        self.assertIn("capture_duration_mismatch", result["reasons"])
        self.assertFalse(result["channel_clear"])

    def test_invalid_labels_remain_visible_without_becoming_truth(self):
        row = self.row()
        for label in (None, {"value": "busy"},
                      {"value": "busy", "independent_of_estimator": True,
                       "method": "energy_threshold", "basis": "same estimator"}):
            row["label"] = label
            report = self.evaluate([row])
            self.assertEqual(report["results"][0]["state"], "busy")
            summary = report["by_evidence_kind"]["synthetic_fixture"]
            self.assertEqual(summary["rejected_label_count"], 1)
            self.assertEqual(sum(summary["label_counts"].values()), 0)

    def test_escape_duplicate_ids_and_invalid_profile_are_rejected(self):
        row = self.row()
        row["wav"] = "../outside.wav"
        self.assertIn("wav_path_outside_manifest", self.evaluate([row])["results"][0]["reasons"])
        with self.assertRaisesRegex(ValueError, "unique"):
            self.evaluate([row, row])
        profile = copy.deepcopy(self.profile)
        profile["clear_below_dbfs"] = -20
        with self.assertRaisesRegex(ValueError, "thresholds"):
            self.evaluate([self.row()], profile)
        profile = copy.deepcopy(self.profile)
        profile["clear_support_basis"] = ""
        with self.assertRaisesRegex(ValueError, "qualification basis"):
            self.evaluate([self.row()], profile)

    def test_reproducible_hashes_and_reports(self):
        row = self.row()
        report = self.evaluate([row])
        self.assertEqual(report, self.evaluate([row]))
        changed = copy.deepcopy(self.profile)
        changed["profile_id"] = "new-profile"
        changed_report = self.evaluate([row], changed)
        self.assertNotEqual(report["profile_sha256"], changed_report["profile_sha256"])
        self.assertNotEqual(report["manifest_sha256"], changed_report["manifest_sha256"])

    def test_report_rounding_does_not_grant_clear_at_threshold_boundary(self):
        row = self.row("boundary", 0.001, "unknown")
        measured = {"frames": 48000, "duration_ms": 1000,
                    "rms_dbfs": -49.9999999999, "peak_fraction": 0.01,
                    "dc_energy_fraction": 0.0, "clipped_samples": 0}
        with mock.patch.object(occupancy, "wav_metrics", return_value=(row["sha256"], measured)):
            result = self.evaluate([row])["results"][0]
        self.assertEqual(result["signal"]["rms_dbfs"], -50.0)
        self.assertEqual(result["state"], "unknown")
        self.assertFalse(result["channel_clear"])


if __name__ == "__main__":
    unittest.main()
