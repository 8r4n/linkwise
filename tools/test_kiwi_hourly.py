import unittest
from datetime import datetime, timedelta
from decimal import Decimal

from kiwi_hourly import revise, signals, UTC, SCENARIOS


class TestHourly(unittest.TestCase):
    def setUp(self):
        self.visits = []
        for i in range(24):
            slot = datetime(2026, 12, 22, 5, 26) + timedelta(hours=i)
            self.visits.append(dict(scheduled_utc=slot.strftime(UTC), status='complete',
                                    first_utc=slot.strftime(UTC), center_hz='7100000',
                                    last_utc=(slot + timedelta(seconds=30)).strftime(UTC),
                                    sampled='150', valid='148', max_gap_s='0.3',
                                    p10_dbm='-98', median_dbm='-94.90', p90_dbm='-90'))
        self.power = signals(dict(MHz='7.10', hour_PST=h, SSN=s,
                                  median_dBm=str(Decimal(-100) + h + Decimal(s)/100))
                             for h in range(24) for s in SCENARIOS)

    def test_join_and_subtract(self):
        extra = dict(self.visits[0], center_hz='7102000', median_dbm='-80')
        rows = revise([extra] + self.visits[::-1], self.power)
        self.assertEqual(rows[0]['slot_pst'], '2026-12-21T21:26:00')
        self.assertEqual(rows[3]['slot_pst'], '2026-12-22T00:26:00')
        self.assertEqual(rows[0]['snr_25_db'], Decimal('16.15'))
        self.assertEqual(rows[3]['snr_125_db'], Decimal('-3.85'))
        self.assertEqual(rows[-1]['slot_pst'], '2026-12-22T20:26:00')

    def test_gaps_and_partial_visits(self):
        self.visits[0].update(first_utc='', status='busy')
        self.visits[1].update(max_gap_s='1.1')
        self.visits[2].update(valid='29')
        self.visits[3].update(last_utc=self.visits[3]['first_utc'])
        self.visits[4].update(status='partial')
        rows = revise(self.visits, self.power)
        for row in rows[:4]:
            self.assertEqual(row['snr_75_db'], '')
        self.assertEqual(rows[4]['quality'], 'used')

    def test_interim_only_trims_pending_tail(self):
        for row in self.visits[10:]:
            row.update(status='pending', first_utc='')
        self.visits[9].update(status='busy', first_utc='')
        with self.assertRaises(ValueError):
            revise(self.visits, self.power)
        result = revise(self.visits, self.power, interim=True)
        self.assertEqual(len(result), 10)
        self.assertEqual(result[-1]['quality'], 'missing')
        self.visits[1].update(status='pending')
        with self.assertRaises(ValueError):
            revise(self.visits, self.power, interim=True)
        for row in self.visits:
            row.update(status='pending')
        with self.assertRaises(ValueError):
            revise(self.visits, self.power, interim=True)

    def test_unfinished_duplicate_or_missing(self):
        for visits in (self.visits[:-1], self.visits + [self.visits[-1]],
                       [dict(self.visits[0], status='pending')] + self.visits[1:]):
            with self.assertRaises(ValueError):
                revise(visits, self.power)
        with self.assertRaises(ValueError):
            signals([])


if __name__ == '__main__':
    unittest.main()
