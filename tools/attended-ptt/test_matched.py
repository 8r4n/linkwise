"""Private temporary journals, fake CI-V, no physical audio or transmitter."""

import hashlib
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from loopback import wav
from phone import Panel
from phone_run import authorize, review, start_on_hold
from station import FIVE, ZERO, Journal, validate, waveform
from supervisor import Session, run_armed
from test_attended import Fake, Player
from test_phone import pair
from test_sweep import one_count


def control():
    return dict(one_count(), purpose=ZERO, gain_permille=0, max_forward_code=1)


def signal(prior):
    return dict(control(), purpose=FIVE, rehearsal=prior, gain_permille=50,
                frame_id="HABCD1234", approval="second", sha256="3"*64)


class Matched(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.j = Journal(Path(tmp.name))
        self.addCleanup(self.j.owner.close)
        self.p = start_on_hold(control(), self.j.root)
        self.j.check_prior(self.p)
        self.r = Fake(self.p)
        self.a = Player()
        self.a.pcm = dict(peak_counts=0, rms_counts=0, clips=0)
        self.a.calculated_ns = time.monotonic_ns()
        self.s = Session(self.r, self.a, self.j, self.p)
        self.s.mixer_check = lambda observe: observe(1, (118, 118))

    def start(self):
        permit = self.s.command(dict(op="permit", session=self.s.sid, revision=1))
        self.assertEqual(permit["max_key_up_ms"], 1200)
        self.s.command(dict(op="start", session=self.s.sid, permit=permit["transmit_permit_id"]))

    def play(self):
        self.start()
        self.s.play_at = 0
        self.s.tick()
        self.assertTrue(self.a.playing)
        self.a.first_ns = self.a.progress_ns = time.monotonic_ns()
        self.a.progress = 40000
        for _ in range(10):
            self.s.poll_at = 0
            self.s.tick()

    def finish(self):
        self.s.tx_ns -= 1_000_000_000
        self.s.tick()
        self.s.finish()
        self.assertTrue(self.s.released and self.a.stopped)
        self.assertFalse(self.s.audio_complete)

    def close(self):
        a, b = pair()
        with a, b:
            b.send(json.dumps(dict(op="review", quiet=True, accept=False, readings=[])).encode())
            review(a, self.j, self.r, self.p["device_sha256"], sweep=True)
            self.assertFalse(json.loads(b.recv(4096))["eligible"])

    def test_scope(self):
        for p in (control(), signal("a"*32)):
            authorize(p, p["purpose"])
            for field, value in (("power_code", 1), ("gain_permille", 100), ("usb_gain", 240),
                                 ("max_forward_code", 2), ("release_ms", 501), ("lead_ms", 119)):
                with self.subTest(field=field), self.assertRaises(ValueError):
                    validate(dict(p, **{field: value}))
            with self.assertRaisesRegex(ValueError, "phone hold"):
                run_armed(self.j, self.r, start_on_hold(p, self.j.root), b"", console=object())
        for bad in (signal("none"), dict(control(), rehearsal="a"*32),
                    dict(control(), gain_permille=50), dict(signal("a"*32), gain_permille=0)):
            with self.assertRaises(ValueError):
                validate(bad)
        self.assertFalse(self.r.writes)

    def test_silence(self):
        zeros = bytes(516096)
        for pcm in (zeros, b"x" + zeros[1:]):
            data = wav(pcm)
            p = dict(self.p, sha256=hashlib.sha256(data).hexdigest())
            if pcm == zeros:
                self.assertEqual(waveform(p, data, None), pcm)
            else:
                with self.assertRaisesRegex(ValueError, "silent reference"):
                    waveform(p, data, None)
                with self.assertRaisesRegex(ValueError, "nonzero"):
                    run_armed(self.j, self.r, p, pcm, operator=unittest.mock.Mock())
        self.assertFalse(self.r.writes)

    def test_complete_review_once(self):
        self.play()
        self.finish()
        self.assertTrue(self.j.completed(self.s.sid))
        following = signal(self.s.sid)
        with self.assertRaises(FileNotFoundError):
            self.j.check_prior(following)
        self.close()
        self.j.check_prior(following)
        for pcm in (bytes(516096), b"\xff\x7f" + bytes(516094)):
            with self.assertRaisesRegex(ValueError, "invalid 5%"):
                run_armed(self.j, self.r, start_on_hold(following, self.j.root), pcm,
                          operator=unittest.mock.Mock())
        for changed in (dict(load_watts=60), dict(max_swr_code=12), dict(sha256=self.p["sha256"]),
                        dict(device_sha256="a"*64), dict(approval=self.p["approval"])):
            with self.assertRaises(ValueError):
                self.j.check_prior(dict(following, **changed))
        self.j.consume("second", following)
        with self.assertRaises(ValueError):
            self.j.check_prior(following)

    def test_missing_progress(self):
        self.play()
        self.s.last_frames = self.a.progress = 100
        self.finish()
        self.assertEqual(self.s.fault, "incomplete matched observation")
        self.close()
        with self.assertRaises(ValueError):
            self.j.check_prior(signal(self.s.sid))

    def test_early_alc(self):
        self.start()
        self.s.checks = iter(["alc"])
        self.r.fields["alc"] = "0001"
        self.s.tick()
        self.assertFalse(self.a.playing)
        self.assertEqual(self.s.fault, "sweep endpoint alc")
        self.assertTrue(self.s.released)

    def test_repeated_alc(self):
        self.play()
        self.s.checks = iter(["alc"]*2)
        self.r.fields["alc"] = "0001"
        for _ in range(2):
            self.s.poll_at = 0
            self.s.tick()
        self.assertTrue(self.s.alc_one_used and self.s.released)
        self.assertEqual(self.s.fault, "sweep endpoint alc")
        self.close()
        with self.assertRaises(ValueError):
            self.j.check_prior(signal(self.s.sid))

    def test_deadline_before_window(self):
        self.play()
        self.s.deadline = time.monotonic() + 0.02
        self.finish()
        self.assertEqual(self.s.fault, "hard deadline")

    def test_heartbeat_loss(self):
        self.play()
        self.s.pulse_end = 0
        self.finish()
        self.assertEqual(self.s.fault, "heartbeat lost")


class Interface(unittest.IsolatedAsyncioTestCase):
    async def test_requires_matched_page(self):
        for action in (ZERO, FIVE):
            panel = Panel("127.0.0.1", 8743, action)
            message = dict(op="pair", code=panel.code, alcOne=1, sweep=1)

            class Peer:
                remote_address = ("127.0.0.1", 1)

                async def recv(self):
                    return json.dumps(message)

            peer = Peer()
            with patch("phone_run.operate") as operate:
                await panel.handle(peer)
                self.assertFalse(panel.claimed)
                message["matched"] = 1
                await panel.handle(peer)
                operate.assert_awaited_once_with(peer, action)
