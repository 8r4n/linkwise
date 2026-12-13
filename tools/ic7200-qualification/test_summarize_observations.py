"""Public receipt extraction preserves failures and excludes private fields."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location("summarize_observations", Path(__file__).with_name("summarize-observations.py"))
summary = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(summary)


class PublicReceiptTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "private-receipt.json"
        state = {"frequency_hz": 15000000, "mode": "USB", "passband_hz": 2400,
                 "ptt_asserted": None, "field_errors": {"ptt_asserted": "invalid radio response: t: RPRT -11"}}
        ok = {"sample_index": 0, "elapsed_ms": 150, "raw_response": {"result": {"structuredContent": {
            "status": "ok", "data": state, "request_id": "12345678-1234-1234-1234-123456789012",
            "errors": []}}}, "assessment": {"valid_for_use": True, "reason": "response_timestamp_within_limit",
            "response_age_ms": 20, "usable_values": state}, "channel_clear_allowed": False, "occupancy_outcome": "unknown"}
        failed = copy.deepcopy(ok)
        failed.update(sample_index=1, raw_response={"result": {"structuredContent": {"status": "unavailable", "data": None,
                      "errors": ["RADIO_UNAVAILABLE: no radio state fields could be read"]}}})
        failed["assessment"] = {"valid_for_use": False, "reason": "unavailable", "response_age_ms": None, "usable_values": None}
        self.source = {"mode": "hardware", "started_utc": "2026-12-13T23:00:00Z", "completed_utc": "2026-12-13T23:00:02Z",
            "metadata": {"candidate_commit": "fixture", "transceiver": "Icom IC-7200", "firmware": {"status": "unknown"},
                         "hamlib_version": "4.7.2", "backend_model_id": 3061, "private_note": "SENSITIVE_METADATA"},
            "binary": {"path": "/home/SENSITIVE_USER/bin/linkwise", "sha256": "a" * 64, "version_output": "linkwise 0.1.0"},
            "forced_environment": {"LINKWISE_RIGCTLD_ADDR": "192.0.2.123:4532"},
            "samples": [ok, failed], "latest_usable_state": None, "server_stderr": "SENSITIVE_STDERR"}

    def extract(self):
        self.path.write_text(json.dumps(self.source))
        return summary.extract(self.path, "fixture_schema_only")

    def test_allowlist_excludes_private_metadata_paths_endpoints_and_rpc_ids(self):
        result = self.extract()
        text = json.dumps(result)
        for excluded in ("SENSITIVE", "192.0.2.123", "12345678-1234-1234-1234-123456789012"):
            self.assertNotIn(excluded, text)
        self.assertEqual(result["summary"]["timestamp_usable_partial_snapshots"], 1)
        self.assertEqual(result["summary"]["unusable_samples"], 1)
        self.assertEqual(result["summary"]["failed_samples_with_usable_values"], 0)
        self.assertEqual(result["samples"][0]["usable_values"]["field_errors"]["ptt_asserted"],
                         "invalid radio response: t: RPRT -11")
        self.assertIn("RADIO_UNAVAILABLE", result["samples"][1]["api_errors"][0])

    def test_private_diagnostic_is_explicitly_omitted_instead_of_published(self):
        field = self.source["samples"][0]["assessment"]["usable_values"]["field_errors"]
        field["ptt_asserted"] = "unavailable at /dev/serial/by-id/PRIVATE_DEVICE"
        value = self.extract()["samples"][0]["usable_values"]["field_errors"]["ptt_asserted"]
        self.assertIn("omitted", value)
        self.assertNotIn("PRIVATE_DEVICE", value)

    def test_a_source_failure_with_old_values_is_counted_not_hidden(self):
        self.source["samples"][1]["assessment"]["usable_values"] = self.source["samples"][0]["assessment"]["usable_values"]
        self.assertEqual(self.extract()["summary"]["failed_samples_with_usable_values"], 1)


if __name__ == "__main__":
    unittest.main()
