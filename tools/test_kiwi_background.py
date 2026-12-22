import unittest
from datetime import datetime, timedelta

from kiwi_background import CHANNELS, summarize
from kiwi_hourly import UTC


class BackgroundTest(unittest.TestCase):
    def setUp(self):
        self.rows = []
        for i in range(24):
            t = datetime(2026, 12, 22, 16, 37) + timedelta(hours=i)
            for hz, duration in CHANNELS.values():
                self.rows.append(dict(scheduled_utc=t.strftime(UTC), center_hz=hz,
                                      status='complete', first_utc=t.strftime(UTC),
                                      last_utc=(t+timedelta(seconds=duration)).strftime(UTC),
                                      sampled=duration*5, valid=duration*5, max_gap_s='0.24',
                                      p10_dbm='-96', median_dbm='-94', p90_dbm='-92'))

    def test_slot_and_independent_filters(self):
        self.rows[0]['max_gap_s'] = '1.1'
        self.rows[4]['valid'] = 14
        results = summarize(reversed(self.rows))
        self.assertEqual(results[0]['slot_pst'], '2026-12-22T08:37:00')
        self.assertEqual(results[-1]['slot_pst'], '2026-12-23T07:37:00')
        self.assertEqual(results[0]['primary_median_dbm'], '')
        self.assertEqual(results[0]['lower_median_dbm'], '-94')
        self.assertEqual(results[1]['lower_quality'], 'excluded')
        self.assertEqual(results[1]['primary_quality'], 'used')

    def test_missing_and_pending(self):
        for row in self.rows[-6:]:
            row.update(status='busy', first_utc='', median_dbm='')
        for row in self.rows[-3:]:
            row.update(status='pending')
        results = summarize(self.rows)
        self.assertEqual(results[-2]['primary_quality'], 'missing')
        self.assertEqual(results[-1]['primary_quality'], 'pending')
        self.assertFalse(results[-2]['lower_median_dbm'])

    def test_invalid_schedule(self):
        for rows in [self.rows[:-1], self.rows[3:], self.rows + self.rows[:1],
                     [dict(self.rows[0], center_hz=7100000)] + self.rows[1:]]:
            with self.assertRaises(ValueError):
                summarize(rows)


if __name__ == '__main__':
    unittest.main()
