"""Offline regression checks. Set REHEARSAL_BINARY to enable the stdio mission."""
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import rehearse as m


class Mission(unittest.TestCase):
    def test_schema_drift_and_unadvertised_arguments_stop_calls(self):
        schema = dict(type="object", required=["grant_id"],
                      properties={"grant_id": {"type": "string"}})
        m.validate_args(schema, {"grant_id": "known"})
        for args in ({}, {"grant_id": 2}, {"grant_id": "known", "scenario": "hidden"}):
            with self.assertRaises(RuntimeError):
                m.validate_args(schema, args)

    def test_recovery_cannot_start_or_control(self):
        catalog = dict(tools=[dict(name=k, inputSchema={"type": "object"})
                              for k in m.READS | m.ACTIONS])
        with tempfile.TemporaryDirectory() as temp, \
                patch.object(m.Client, "rpc", side_effect=[dict(protocolVersion=m.PROTOCOL), catalog]), \
                patch.object(m.Client, "send"), patch.object(m.Client, "check_radio"):
            client = m.Client(None, Path(temp), recovery=True, trace=None)
            for tool in m.ACTIONS | {"radio_ptt_request", "radio_set_control"}:
                with self.assertRaisesRegex(RuntimeError, "allowlist"):
                    client.call(tool)

    def test_receipt_blocks_even_a_write_capable_client_without_dispatch(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(m.Client, "rpc") as rpc:
            root = Path(temp)
            client = m.Client.__new__(m.Client)
            client.root = root
            client.allowed = m.READS | m.ACTIONS
            m.persist_inhibit(root, [dict(attempt=dict(attempt_id="missing"))], [], m.arm_inhibit(root))
            for contents in (None, b"", b'{"mode":"ready"}'):
                if contents is not None:
                    (root / m.RECEIPT).write_bytes(contents)
                for tool in m.ADMISSION:
                    with self.assertRaises(m.ReceiveOnly):
                        client.call(tool)
                with self.assertRaises(m.ReceiveOnly):
                    with m.station("must-not-launch", root):
                        self.fail("launched a server with unresolved evidence")
            rpc.assert_not_called()

    def test_pending_receipt_survives_failed_replacement(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pending = m.arm_inhibit(root)
            m.check_admission(root, pending)
            with self.assertRaises(m.ReceiveOnly):
                m.check_admission(root)
            with patch.object(m.os, "replace", side_effect=OSError("failed write")):
                with self.assertRaisesRegex(OSError, "failed write"):
                    m.persist_inhibit(root, [dict(attempt=dict(attempt_id="a"))], [], pending)
            self.assertEqual((root / m.RECEIPT).read_bytes(), pending)
            m.check_admission(root, pending)
            (root / m.RECEIPT).write_bytes(b"")
            with self.assertRaises(m.ReceiveOnly):
                m.check_admission(root, pending)

    def test_receipt_sync_failure_prevents_dispatch(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(m.Client, "rpc") as rpc:
            root = Path(temp)
            client = m.Client.__new__(m.Client)
            client.root = root
            client.allowed = m.ACTIONS
            client.schemas = {"link_prepare_candidate": {"type": "object"}}
            with patch.object(m.os, "fsync", side_effect=OSError("sync failed")):
                with self.assertRaisesRegex(OSError, "sync failed"):
                    client.call("link_prepare_candidate")
            rpc.assert_not_called()
            with self.assertRaises(m.ReceiveOnly):
                m.check_admission(root)

    @unittest.skipUnless(os.environ.get("REHEARSAL_BINARY"), "supply trusted Linux linkwise binary")
    def test_failure_after_durable_start_blocks_fresh_admission(self):
        binary = Path(os.environ["REHEARSAL_BINARY"]).resolve(strict=True)
        original = m.Client.rpc

        def lose_start_reply(client, method, params):
            response = original(client, method, params)
            if params.get("name") == "link_start_session":
                raise RuntimeError("lost start reply")
            return response

        def fail_after_start(client, method, params):
            if params.get("name") == "link_abort_session":
                raise RuntimeError("post-start check")
            return original(client, method, params)

        wait = m.subprocess.Popen.wait

        def bad_exit(process, timeout=None):
            wait(process, timeout=timeout)
            return 1

        # The first fault occurs before the driver knows the attempt ID.
        # Later cases cover active-child cleanup, exit checks and restart audit.
        failures = {
            "lost start reply": patch.object(m.Client, "rpc", lose_start_reply),
            "post-start check": patch.object(m.Client, "rpc", fail_after_start),
            "unexpected server exit": patch.object(m.subprocess.Popen, "wait", bad_exit),
            "audit failed": patch.object(m, "verify_attempts", side_effect=RuntimeError("audit failed")),
        }
        for name, fault in failures.items():
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temp:
                root = Path(temp) / "abort"
                with fault, self.assertRaisesRegex(RuntimeError, name):
                    m.run_case(binary, root, "abort")
                events = [json.loads(p.read_bytes())["event"]["type"]
                          for p in (root / "journal").glob("*.json")]
                self.assertIn("started", events)
                self.assertIn("pending_mission", json.loads((root / m.RECEIPT).read_bytes()))
                with self.assertRaises(m.ReceiveOnly):
                    m.check_admission(root)
                with self.assertRaises(m.ReceiveOnly):
                    with m.station("must-not-launch", root):
                        self.fail("started a server after an incomplete mission")

    def test_reconciliation_rejects_missing_duplicate_or_invented_evidence(self):
        row = dict(attempt_id="a", ranking_id="r", channel_id="c", started_at="before",
                   scenario_id="s", simulated=True, execution="scripted_shadow")
        start = dict(prepared_id="p", grant_id="g", attempt=dict(row, outcome="active"))
        end = dict(row, outcome="interrupted", ended_at="after", client_transfer=None,
                   modem_connected=None, cms_accepted=None, recipient_delivered=None,
                   release_confirmed=None)
        prep = dict(id="p", ranking_id="r", channel_id="c")
        events = [dict(type="preparing", data=prep), dict(type="prepared", data=prep),
                  dict(type="authorized", data=dict(id="g", prepared_id="p")),
                  dict(type="started", data=start), dict(type="attempt", data=end)]
        metrics = dict(attempted=1, simulated=True, modem_connected=0, modem_outcome_known=0,
                       client_transfer_confirmed=0, client_outcome_known=0)
        self.assertEqual(m.verify_attempts("kill", [start], events, [end], metrics), [end])
        changed = deepcopy(events)
        changed[2]["data"]["id"] = "unrelated"
        for bad in (events[:-1], events + events, changed, events[::-1]):
            with self.assertRaises(RuntimeError):
                m.verify_attempts("kill", [start], bad, [end], metrics)
        for key in ("cms_accepted", "recipient_delivered", "release_confirmed"):
            wrong = dict(end, **{key: True})
            with self.assertRaises(RuntimeError):
                m.verify_attempts("kill", [start], events[:-1] + [dict(type="attempt", data=wrong)],
                                  [wrong], metrics)
        with self.assertRaises(RuntimeError):
            m.verify_attempts("kill", [start], events, [end], dict(metrics, attempted=2))

    @unittest.skipUnless(os.environ.get("REHEARSAL_BINARY"), "supply trusted Linux linkwise binary")
    def test_real_mcp_mission_with_host_settings_ignored(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(
                os.environ, LINKWISE_RADIO_BACKEND="invalid", LINKWISE_OLM_CONFIG="absent"):
            root = Path(temp) / "trial"
            binary = Path(os.environ["REHEARSAL_BINARY"])
            result = m.run(binary, root)
            self.assertEqual(result, dict(
                cases=11, attempts=11, rankings_matched=14, unknown_release=2, failed_release=1,
                promotion="blocked", receipt_denials=3, unknown_recipient=11, comparison=dict(
                    two_route_cases=3, local_transfers=dict(newest_only=1, oldest_only=1,
                                                          deployed_with_retry=2, oracle_ceiling=2))))
            self.assertEqual(root.stat().st_mode & 0o077, 0)
            self.assertEqual({p.parent.name for p in root.glob("*/" + m.RECEIPT)},
                             {"kill", "disk_limit", "release_fault"})
            for case in m.CASES:
                readback = (root / case / "recovery.jsonl").read_text().splitlines()
                self.assertTrue({json.loads(line)["tool"] for line in readback} <= m.READS)
            pressure = (root / "disk_limit" / "mission.jsonl").read_text().splitlines()
            self.assertIn(("link_abort_session", "failed"),
                          [(r["tool"], r["status"]) for r in map(json.loads, pressure)])
            with self.assertRaises(FileExistsError):
                m.run(binary, root)


if __name__ == "__main__":
    unittest.main()
