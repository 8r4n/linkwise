#!/usr/bin/env python3
"""Offline safety-contract tests; never opens a radio or starts a backend."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location('readonly_backend',
    Path(__file__).with_name('start-readonly-backend.py'))
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


def static_dump(ptt='None', dcd='None'):
    # Hamlib's selected configuration differs from capability labels. This
    # independent protocol fixture retains DCD "Rig capable" intentionally.
    return '''ptt_type: "Push-To-Talk interface type override"
    Default: RIG, Value: %s
dcd_type: "Data Carrier Detect interface type override"
    Default: RIG, Value: %s
auto_power_on: "Power on"
    Default: 0, Value: 0
auto_power_off: "Power off"
    Default: 0, Value: 0
rts_state: "RTS"
    Default: Unset, Value: OFF
dtr_state: "DTR"
    Default: Unset, Value: OFF
poll_interval: "Polling"
    Default: 1000, Value: 0
cache_timeout: "Cache"
    Default: 500, Value: 0
PTT type: None
DCD type: Rig capable
''' % (ptt, dcd)


class SafetyContract(unittest.TestCase):
    def test_selected_none_accepted_despite_static_dcd_capability(self):
        self.assertEqual(launcher.parse_static_profile(static_dump())['dcd_type'], 'None')

    def test_backend_ptt_default_rejected_even_if_summary_claims_none(self):
        with self.assertRaises(launcher.Refusal):
            launcher.parse_static_profile(static_dump(ptt='RIG'))

    def test_missing_dcd_selection_is_not_inferred_from_other_safe_fields(self):
        with self.assertRaises(launcher.Refusal):
            launcher.parse_static_profile(static_dump().replace('    Default: RIG, Value: None\nauto_power_on', 'auto_power_on'))

    def test_changed_binary_refused_before_any_software_command(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            records = []
            for name in ['rigctl', 'rigctld']:
                binary = root/name
                binary.write_text('#!/bin/sh\nexit 0\n')
                binary.chmod(0o755)
                records.append({'name':name, 'path':str(binary), 'sha256':'0'*64})
            receipt = root/'receipt.json'
            receipt.write_text(json.dumps({'hamlib_version':'4.7.2',
                'hamlib_source_sha256':launcher.SOURCE_SHA256, 'artifacts':records}))
            with mock.patch.object(launcher.subprocess, 'run') as execute, \
                 mock.patch.object(launcher.os, 'geteuid', return_value=1001), \
                 mock.patch.object(launcher.sys, 'argv', [
                     'start-readonly-backend.py', '--runtime-receipt', str(receipt),
                     '--serial-by-id', '/dev/serial/by-id/unused-test-device']):
                with self.assertRaisesRegex(launcher.Refusal, 'hash'):
                    launcher.main()
                execute.assert_not_called()


if __name__ == '__main__':
    unittest.main()
