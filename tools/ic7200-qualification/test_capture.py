"""Offline recorder tests: generated WAVs and a fake arecord, never ALSA."""

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import capture


FAKE_ARECORD = r'''#!/usr/bin/env python3
import os, sys, wave
from pathlib import Path
with open(os.environ['CAPTURE_FIXTURE_LOG'], 'a') as log:
    log.write('called\n')
scenario = os.environ.get('CAPTURE_FIXTURE_SCENARIO', 'normal')
seconds = int(next(value.split('=',1)[1] for value in sys.argv if value.startswith('--duration=')))
target = Path(sys.argv[-1])
with wave.open(str(target), 'wb') as output:
    output.setparams((2, 2, 48000, 0, 'NONE', 'not compressed'))
    output.writeframes(b'\x01\x00\xff\xff' * (seconds * 48000))
if scenario == 'truncated':
    target.write_bytes(target.read_bytes()[:-100])
elif scenario == 'oversized':
    with target.open('ab') as output:
        output.write(b'\0' * 70000)
elif scenario == 'gap':
    sys.stderr.write('overrun!!! (at least 4.000 ms long)\n')
elif scenario == 'late_gap':
    sys.stderr.write('x' * 9000 + '\noverrun!!!\n')
elif scenario == 'nonzero':
    sys.stderr.write('input unavailable\n')
    sys.exit(7)
'''


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.recorder = self.root / 'arecord'
        self.recorder.write_text(FAKE_ARECORD)
        self.recorder.chmod(0o700)
        self.log = self.root / 'calls'
        self.output = self.root / 'recordings'

    def invoke(self, scenario='normal'):
        arguments = [str(Path(capture.__file__)), '--output', str(self.output),
                     '--seconds', '1', '--clips', '3', '--interval-seconds', '0']
        environment = {'PATH': str(self.root) + os.pathsep + os.environ.get('PATH',''),
                       'CAPTURE_FIXTURE_SCENARIO': scenario,
                       'CAPTURE_FIXTURE_LOG': str(self.log)}
        old_umask = os.umask(0o077)
        try:
            with patch.object(sys, 'argv', arguments), patch.dict(os.environ, environment):
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    status = capture.main()
        finally:
            os.umask(old_umask)
        report = json.loads((self.output / 'capture-index.json').read_text())
        return status, report

    def test_complete_payload_and_tool_provenance(self):
        status, report = self.invoke()
        self.assertEqual(status, 0)
        self.assertEqual(len(report['clips']), 3)
        self.assertEqual(report['capture_tool_sha256'],
                         hashlib.sha256(Path(capture.__file__).read_bytes()).hexdigest())
        for row in report['clips']:
            self.assertTrue(row['completed'])
            self.assertTrue(row['wav_valid'])
            self.assertEqual(row['validated_pcm_bytes'], 48000 * 2 * 2)
            self.assertEqual(row['sha256'], hashlib.sha256(
                (self.output / row['wav']).read_bytes()).hexdigest())
        self.assertEqual(len(self.log.read_text().splitlines()), 3)

    def test_expected_header_with_truncated_pcm_stops_series(self):
        status, report = self.invoke('truncated')
        self.assertEqual(status, 1)
        self.assertEqual(len(report['clips']), 1)
        row = report['clips'][0]
        self.assertEqual(row['observed_wav']['frames'], 48000)
        self.assertEqual(row['validated_pcm_bytes'], 48000 * 2 * 2 - 100)
        self.assertFalse(row['wav_valid'])
        self.assertFalse(row['completed'])
        self.assertIn('truncated', row['wav_error'])
        self.assertEqual(len(self.log.read_text().splitlines()), 1)

    def test_oversized_wav_is_rejected_before_unbounded_hashing(self):
        status, report = self.invoke('oversized')
        self.assertEqual(status, 1)
        row = report['clips'][0]
        self.assertFalse(row['wav_valid'])
        self.assertFalse(row['completed'])
        self.assertIn('size limit', row['wav_error'])
        self.assertNotIn('sha256', row)

    def test_recorder_gap_rejects_complete_wav_and_stops(self):
        for scenario in ('gap', 'late_gap'):
            with self.subTest(scenario=scenario):
                self.output = self.root / scenario
                status, report = self.invoke(scenario)
                self.assertEqual(status, 1)
                self.assertEqual(len(report['clips']), 1)
                row = report['clips'][0]
                self.assertTrue(row['wav_valid'])
                self.assertTrue(row['recorder_reported_gap'])
                self.assertFalse(row['continuous'])
                self.assertFalse(row['completed'])
                self.assertEqual(row['stderr_truncated'], scenario == 'late_gap')
                self.assertLessEqual(len(row['stderr']), capture.MAX_STDERR_BYTES)

    def test_nonzero_recorder_exit_stops_even_with_complete_wav(self):
        status, report = self.invoke('nonzero')
        self.assertEqual(status, 1)
        self.assertEqual(len(report['clips']), 1)
        row = report['clips'][0]
        self.assertEqual(row['exit_code'], 7)
        self.assertTrue(row['wav_valid'])
        self.assertFalse(row['completed'])
        self.assertFalse(row['continuous'])
        self.assertEqual(len(self.log.read_text().splitlines()), 1)

    def test_existing_output_is_preserved_without_invoking_recorder(self):
        self.output.mkdir()
        marker = self.output / 'do-not-overwrite'
        marker.write_text('prior evidence\n')
        with self.assertRaises(SystemExit) as failure:
            self.invoke()
        self.assertEqual(failure.exception.code, 2)
        self.assertEqual(marker.read_text(), 'prior evidence\n')
        self.assertFalse(self.log.exists())

    def test_timeout_retains_partial_stderr_and_stops(self):
        failure = subprocess.TimeoutExpired(['fake-arecord'], 9,
                                             stderr=b'partial recorder error: overrun\n')
        with patch.object(capture.subprocess, 'run', side_effect=failure):
            status, report = self.invoke()
        self.assertEqual(status, 1)
        self.assertEqual(len(report['clips']), 1)
        row = report['clips'][0]
        self.assertTrue(row['timed_out'])
        self.assertIsNone(row['exit_code'])
        self.assertEqual(row['stderr'], 'partial recorder error: overrun\n')
        self.assertTrue(row['recorder_reported_gap'])
        self.assertFalse(row['completed'])
        self.assertIn('deadline', row['timeout_reason'])


if __name__ == '__main__':
    unittest.main()
