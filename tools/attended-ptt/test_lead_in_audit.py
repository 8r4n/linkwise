"""Synthetic journal checks. No radio, station configuration or credentials."""

import unittest

from lead_in_audit import analyze


def event(action, ms, **fields):
    return dict(event=action, monotonic_ns=ms * 1000000, **fields)


def trial(*samples):
    return dict(
        status=dict(purpose="dummy-sweep"),
        events=[event("tx", 100), *samples, event("release_requested", 300),
                event("rx", 330), event("rx", 380), event("rx", 425),
                event("rx_check_complete", 426)],
    )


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

    def test_bad_or_ambiguous_journal(self):
        for e in (event("poll", 122, field="alc", raw="0a09"),
                  event("poll", 122, field="alc", raw="0256"),
                  event("tx", 105), event("alsa_first", 120), event("rx", 299)):
            with self.assertRaises(ValueError):
                analyze(trial(e))
