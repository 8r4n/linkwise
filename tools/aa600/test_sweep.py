"""Offline tests with recorded observations and a simulated AA-600."""
import csv
import io
from pathlib import Path
import unittest
from unittest.mock import patch

import sweep


class TestSweep(unittest.TestCase):
    def test_reference(self):
        self.assertEqual(sweep.swr(50, 0), 1)
        self.assertAlmostEqual(sweep.swr(100, 0), 2)
        self.assertAlmostEqual(sweep.swr(25, 0), 2)
        self.assertAlmostEqual(sweep.swr(50, -50), 2.61803398875)
        for r in [float('nan'), float('inf'), -1, 0]:
            with self.assertRaises(ValueError):
                sweep.swr(r, 0)

    def test_replay(self):
        data = Path(__file__).resolve().parents[2] / 'lab-notes/evidence/2026-12-23-aa600.csv'
        with data.open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 453)
        for run in ['1', '2', '3']:
            for plan in sweep.SCANS:
                if run != '1' and not plan[0].endswith('-center'):
                    continue
                series = [p for p in rows if p['run'] == run and p['scan'] == plan[0]]
                raw = ['%.6f,%s,%s' % (int(p['frequency_hz']) / 1e6, p['r_ohm'], p['x_ohm'])
                       for p in series]
                self.assertEqual([p[-1] for p in sweep.parse(plan, raw)],
                                 [float(p['swr_50']) for p in series])

    def test_bad_sample(self):
        for raw in [['7,50,0'], ['7,50,0', '7,50,0'], ['7,50,0', '7.001,nan,0']]:
            with self.assertRaises(ValueError):
                list(sweep.parse(('test', 7000000, 1000, 1), raw))

    def test_handshake_and_off(self):
        # Firmware 415 acknowledges VER separately. A stale OK could hide a failed command.
        for failed in (False, True):
            commands = []
            link = sweep.Link(-1)

            def respond(data):
                commands.append(data)
                if data == 'VER':
                    link.buf.extend(b'AA-600 415\r\n\r\nOK\r\n')
                elif data.startswith('FRX'):
                    link.buf.extend(b'ERROR\r\n' if failed else b'7,50,0\r\n7.001,50,0\r\nOK\r\n')
                elif data:
                    link.buf.extend(b'\r\nOK\r\n')

            link.send = respond
            self.assertEqual(link.identify(), 'AA-600 415')
            plan = ('test', 7000000, 1000, 1)
            with patch('termios.tcflush'), patch('sys.stdout', new_callable=io.StringIO):
                if failed:
                    with self.assertRaises(ValueError):
                        sweep.capture(link, plan)
                else:
                    self.assertEqual(len(sweep.capture(link, plan)), 2)
            self.assertEqual(commands[:5], ['VER', 'ON', 'FQ7000500', 'SW1000', 'FRX1'])
            self.assertEqual(commands[-1], 'OFF')
            self.assertFalse(link.buf.strip())


if __name__ == '__main__':
    unittest.main()
