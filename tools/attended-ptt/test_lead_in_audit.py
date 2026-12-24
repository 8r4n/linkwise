"""Synthetic journal checks. No radio, station configuration or credentials."""

import hashlib
import unittest

from drive_replay import observations

from lead_in_audit import analyze, replay_alc


def event(action, ms, **fields):
    return dict(event=action, monotonic_ns=ms * 1000000, **fields)


def trial(*samples):
    return dict(
        status=dict(purpose="dummy-sweep"),
        events=[event("tx", 100), *samples, event("release_requested", 300),
                event("rx", 330), event("rx", 380), event("rx", 425),
                event("rx_check_complete", 426)],
    )


class DriveReplay(unittest.TestCase):
    def setUp(self):
        self.record = trial(
            event("mixer_checked", 100, gain_permille=50),
            event("poll", 115, field="forward", raw="0001"),
            event("play", 120), event("alsa_first", 140),
            event("poll", 150, field="alc", raw="0001"),
            event("poll", 180, field="forward", raw="0000"),
            event("poll", 290, field="alc", raw="0001"),
        )
        self.record["status"].update(purpose="dummy-alc-one", frame_id="H12345678",
                                     sha256=hashlib.sha256(b"ref").hexdigest())

    def test_separate_polls(self):
        for purpose in ("dummy-sweep", "dummy-alc-one"):
            self.record["status"]["purpose"] = purpose
            first, last = observations(self.record, b"ref")["positive_alc"]
            self.assertIsNone(first["previous_forward"])
            self.assertEqual(first["after_accept_ms"], 10)
            self.assertEqual(first["next_forward"], dict(raw="0000", offset_ms=30))
            self.assertEqual(last["previous_forward"], dict(raw="0000", offset_ms=-110))
            self.assertIsNone(last["next_forward"])

    def test_wrong_source_and_gain(self):
        with self.assertRaises(ValueError):
            observations(self.record, b"other")
        self.record["events"][1]["gain_permille"] = 100
        with self.assertRaises(ValueError):
            observations(self.record, b"ref")

    def test_no_playback_or_unordered(self):
        self.record["events"][6]["monotonic_ns"] = 145000000
        with self.assertRaisesRegex(ValueError, "unordered"):
            observations(self.record, b"ref")
        self.record["events"].pop(4)
        with self.assertRaisesRegex(ValueError, "no accepted"):
            observations(self.record, b"ref")


class Audit(unittest.TestCase):
    def test_pre_play_trip(self):
        summary = analyze(trial(event("poll", 149, field="alc", raw="0009")))
        self.assertEqual(summary["counts"], {"alc": 1, "forward": 0, "swr": 0})
        self.assertEqual(summary["samples"], [
            dict(ms=49, meter="alc", raw="0009", phase="lead_in")
        ])
        self.assertIsNone(summary["play_ms"])
        self.assertIsNone(summary["first_accept_ms"])
        self.assertEqual(summary["release_to_rx_check_ms"], 126)

    def test_first_accept_can_be_journaled_after_a_poll(self):
        summary = analyze(trial(
            event("play", 130),
            event("poll", 131, field="forward", raw="0001"),
            event("poll", 155, field="swr", raw="0000"),
            event("alsa_first", 140),
        ))
        self.assertEqual([s["phase"] for s in summary["samples"]],
                         ["play_requested", "playback"])
        self.assertEqual(summary["counts"]["alc"], 0)

    def test_preserve_supervisor_release_timer(self):
        data = trial()
        self.assertIsNone(analyze(data)["supervisor_release_ms"])
        data["events"][-1]["elapsed_ms"] = 125.97
        summary = analyze(data)
        self.assertEqual(summary["release_to_rx_check_ms"], 126)
        self.assertEqual(summary["supervisor_release_ms"], 125.97)

    def test_last_count_is_censored(self):
        result = replay_alc(analyze(trial(
            event("play", 130), event("alsa_first", 150),
            event("poll", 170, field="alc", raw="0000"),
            event("poll", 250, field="alc", raw="0001"),
        )))
        self.assertEqual(result["current_stop"]["raw"], "0001")
        self.assertEqual(result["first_nonzero_after_accept_ms"], 100)
        for field in ("playback_above_one_stop", "playback_one_exception_stop", "next_observed_alc"):
            self.assertIsNone(result[field])

    def test_no_pre_play_exception(self):
        for ms in (125, 145):
            result = replay_alc(analyze(trial(
                event("play", 130), event("alsa_first", 150),
                event("poll", ms, field="alc", raw="0001"),
            )))
            self.assertEqual(result["playback_above_one_stop"], result["current_stop"])
            self.assertEqual(result["playback_one_exception_stop"], result["current_stop"])

    def test_hypothetical_followups(self):
        for codes, above, once in [
            ([1, 0], None, None), ([1, 1], None, 1), ([1, 0, 1], None, 1),
            ([1, 2], 2, 2), ([2, 0], 2, 2), ([0, 0], None, None),
        ]:
            samples = [event("poll", 160 + 40*i, field="alc", raw=f"{code:04d}")
                       for i, code in enumerate(codes)]
            result = replay_alc(analyze(trial(event("play", 130), event("alsa_first", 150), *samples)))
            for field, expected in (("playback_above_one_stop", above),
                                    ("playback_one_exception_stop", once)):
                stop = result[field]
                self.assertEqual(int(stop["raw"]) if stop else None, expected)

    def test_reject_unusable_replay(self):
        poll = event("poll", 130, field="alc", raw="0000")
        data = trial(poll)
        data["status"]["purpose"] = "dummy-alc"
        for record in (trial(), data, trial(poll, poll)):
            with self.assertRaises(ValueError):
                replay_alc(analyze(record))

    def test_bad_or_ambiguous_journal(self):
        for e in (event("poll", 122, field="alc", raw="0a09"),
                  event("poll", 122, field="alc", raw="0256"),
                  event("tx", 105), event("alsa_first", 120), event("rx", 299)):
            with self.assertRaises(ValueError):
                analyze(trial(e))
