"""Offline telemetry replay, including missing and early-stop evidence."""

import json
import struct
import time
import unittest
from unittest.mock import Mock

from station import Audio
from telemetry import snapshot
from test_sweep import sweep


class Replay(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.add("armed", 0)
        self.add("config", 5, field="power", raw="0063")
        self.add("tx", 10)

    def add(self, event, ms, **kw):
        self.events.append(dict(event=event, monotonic_ns=ms * 1000000, **kw))

    def fields(self, group="tx", now=300):
        journal = json.loads(json.dumps(self.events))
        return snapshot(group, "session", sweep(), journal, now * 1000000, 10**18)["fields"]

    def test_silent_and_weak_forward_never_imply_a_match(self):
        self.add("poll", 30, field="swr", raw="0000")
        for raw in ("0000", "0001", "0002", "0020", "0256", "bad"):
            self.add("poll", 50, field="forward", raw=raw)
            tx = self.fields()
            self.assertIsNone(tx["swr_ratio"]["value"])
            if raw not in ("0002", "0020"):
                self.assertIsNone(tx["RFPOWER_METER_WATTS"]["value"])

    def test_derived_power_and_timing(self):
        self.add("play", 40)
        self.add("alsa_first", 58)
        self.add("poll", 100, field="forward", raw="0095")
        self.add("poll", 124, field="swr", raw="0080")
        tx = self.fields()
        self.assertEqual(tx["requested_power"]["value"], 0)
        self.assertAlmostEqual(tx["RFPOWER"]["value"], 63/255)
        self.assertEqual(tx["RFPOWER_METER_WATTS"]["value"], 25)
        self.assertEqual(tx["RFPOWER_METER"]["value"], 0.25)
        self.assertEqual(tx["RFPOWER_METER"]["sampled_at_utc"], tx["forward"]["sampled_at_utc"])
        self.assertEqual(tx["forward"]["phase"], "playback")
        self.assertEqual(tx["swr_ratio"]["value"], 2)
        self.assertEqual(tx["forward"]["age_ms"], 200)
        self.assertEqual(self.fields(now=800)["forward"]["validity"], "stale")
        self.assertIsNone(self.fields(now=800)["swr_ratio"]["value"])
        self.assertIsNone(tx["rf_onset"]["value"])

    def test_lead_in_trip_does_not_become_playback(self):
        self.add("poll", 24, field="alc", raw="0001")
        self.add("release_requested", 25)
        self.add("rx", 100)
        self.assertEqual(self.fields()["alc"]["phase"], "lead_in")
        self.assertEqual(self.fields()["ptt"]["phase"], "release")
        self.assertIsNone(self.fields()["forward"]["value"])
        self.assertIsNone(self.fields("audio")["submitted_frames"]["value"])

    def test_mixer_changes_and_partial_playback(self):
        self.add("mixer", 12, left_db=-10, right_db=-10, left_muted=False, right_muted=False)
        self.add("play", 40)
        self.add("poll", 50, field="forward", raw="0021")
        self.add("alsa_first", 60)
        self.add("alsa_progress", 63, frames=128)
        self.add("poll", 64, field="swr", raw="0080")
        self.add("mixer", 75, left_db=-10, right_db=-9, left_muted=False, right_muted=True)
        self.assertEqual(self.fields()["forward"]["phase"], "play_requested")
        self.assertIsNone(self.fields()["swr_ratio"]["value"])
        audio = self.fields("audio")
        self.assertEqual(audio["right_db"]["value"], -9)
        self.assertTrue(audio["right_muted"]["value"])
        self.assertEqual(audio["submitted_frames"]["validity"], "lower_bound")
        self.assertIsNone(audio["underruns"]["value"])

    def test_receiver_missing_negative_and_stale(self):
        self.add("receiver", 1, field="rawstr", raw="0088")
        self.add("receiver", 2, field="width", raw="28")
        self.add("receiver", 3, field="nb", raw="09")
        fields = self.fields("rx")
        self.assertEqual(fields["level:STRENGTH"]["value"], -14)
        self.assertEqual(fields["passband_hz"]["value"], 2400)
        self.assertIsNone(fields["function:NB"]["value"])
        self.assertIsNone(fields["level:AGC"]["value"])
        self.assertEqual(self.fields("rx", 5500)["level:RAWSTR"]["validity"], "stale")

    def test_hamlib_rx_units(self):
        for field, raw in (("agc", "01"), ("preamp", "01"), ("nb_level", "0128")):
            self.add("receiver", 10, field=field, raw=raw)
        fields = self.fields("rx")
        self.assertEqual(fields["level:AGC"]["value"], 2)
        self.assertEqual(fields["agc_mode"]["value"], "fast")
        self.assertEqual(fields["level:PREAMP"]["value"], 10)
        self.assertEqual(fields["level:PREAMP"]["validity"], "nominal")
        self.assertTrue(fields["preamp_enabled"]["value"])
        self.assertAlmostEqual(fields["level:NB"]["value"], 128 / 255, places=6)

    def test_stale_swr_does_not_borrow_fresh_forward(self):
        self.add("poll", 100, field="swr", raw="0080")
        self.add("poll", 180, field="forward", raw="0095")
        self.assertIsNone(self.fields(now=510)["swr_ratio"]["value"])

    def test_partial_pipe_record_and_underrun(self):
        a = Audio.__new__(Audio)
        a.child = Mock()
        a.done, a.progress, a.remainder = False, 0, b""
        a.first_ns = a.progress_ns = None
        record = struct.pack("=QQ", time.monotonic_ns(), 128)
        a.child.stdout.read.side_effect = (record[:3], record[3:])
        a.child.poll.return_value = 11
        a.read_progress()
        self.assertEqual(a.progress, 0)
        with self.assertRaisesRegex(ValueError, "underrun"):
            a.complete()
        self.assertEqual(a.progress, 128)
        self.assertEqual(a.underruns, 1)
