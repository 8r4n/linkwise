"""Offline sweep interlocks. No physical radios, mixer or networking."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from phone_run import authorize, review, start_on_hold
from station import Journal, SWEEP, sweep_mixer, validate, verify
from supervisor import Session
from test_attended import Fake, Player
from test_phone import manual_profile, pair


def sweep():
    p = dict(manual_profile(), purpose=SWEEP, usb_gain=239, load_watts=50, gain_permille=50)
    del p["dial_hz"]
    return p


class Sweep(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.j = Journal(Path(tmp.name))
        self.addCleanup(self.j.owner.close)
        self.p = start_on_hold(sweep(), self.j.root)
        self.r = Fake(self.p)
        self.a = Player()
        self.s = Session(self.r, self.a, self.j, self.p)
        self.s.mixer_check = lambda observe: observe(1, (118, 118))

    def key(self):
        ticket = self.s.command(dict(op="permit", session=self.s.sid, revision=1))
        self.s.command(dict(op="start", session=self.s.sid, permit=ticket["transmit_permit_id"]))
        self.s.play_at = 0

    def sample(self, field, value):
        self.s.checks = iter([field])
        self.r.fields[field] = value
        self.s.poll_at = 0
        self.s.tick()

    def test_bounds(self):
        self.j.check_prior(self.p)
        authorize(sweep(), SWEEP)
        for name, bad in (("gain_permille", 51), ("gain_permille", 100), ("power_code", 1),
                          ("usb_gain", 238), ("max_forward_code", 84), ("max_swr_code", 81),
                          ("release_ms", 501), ("load_watts", 49), ("dial_hz", 7096500)):
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate(dict(sweep(), **{name: bad}))
        with self.assertRaises(ValueError):
            authorize(sweep(), "reception-check")
        for name in ("tuner", "alc", "forward", "swr"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                r = Fake(self.p)
                r.fields[name] = "01" if name == "tuner" else "0001"
                verify(r, self.p)

    def test_missing_mixer_no_key(self):
        self.s.mixer_check = None
        with self.assertRaisesRegex(ValueError, "mixer"):
            self.key()
        self.assertEqual(self.r.writes, [])

    def test_alc_end(self):
        self.key()
        self.sample("alc", "0001")
        self.assertEqual(self.s.fault, "sweep endpoint alc")
        self.assertTrue(self.s.released and self.a.stopped)
        self.assertEqual(self.r.writes, [True, False])
        self.assertEqual(self.s.status()["meters"]["alc"]["peak"], 1)
        self.assertFalse(self.j.completed(self.s.sid))

    def test_forward_end(self):
        self.key()
        self.sample("forward", "0001")
        self.assertTrue(self.s.active)
        self.sample("forward", "0002")
        self.assertEqual(self.s.fault, "sweep endpoint forward")
        self.assertTrue(self.s.released and self.a.stopped)
        self.assertFalse(self.j.completed(self.s.sid))

    def test_next_step_needs_clean_phone_review(self):
        self.key()
        for k in ("alc", "forward", "swr"):
            self.sample(k, "0000")
        self.a.finished = True
        self.s.tick()
        self.s.finish()
        following = dict(sweep(), gain_permille=100, rehearsal=self.s.sid,
                         frame_id="H11223344", approval="step2")
        with self.assertRaises(FileNotFoundError):
            self.j.check_prior(following)
        a, b = pair()
        with a, b:
            b.send(json.dumps(dict(op="review", accept=False, readings=[], quiet=True)).encode())
            review(a, self.j, self.r, self.p["device_sha256"], sweep=True)
            result = json.loads(b.recv(4096))
            self.assertFalse(result["eligible"])
            self.assertIn("ALC 0", result["detail"])
        self.j.check_prior(following)
        with self.assertRaises(ValueError):
            self.j.check_prior(dict(following, gain_permille=200))
        self.j.consume("next", following)
        with self.assertRaises(ValueError):
            self.j.check_prior(following)

    def test_mixer_restored_even_after_exception(self):
        import struct
        import io

        volume = [108, 108]

        def ioctl(fd, operation, raw):
            num = struct.unpack_from("I", raw)[0]
            if operation == 0x40405514:
                return
            if operation == 0xC4C85513:
                self.assertEqual(num, 4)
                volume[:] = struct.unpack_from("qq", raw, 72)
                return
            self.assertEqual(operation, 0xC4C85512)
            name = b"PCM Playback " + (b"Volume" if num == 4 else b"Switch")
            raw[16:16+len(name)] = name
            struct.pack_into("qq", raw, 72, *(volume if num == 4 else (1, 0)))

        with patch("station.open", return_value=io.BytesIO()), patch("station.fcntl.ioctl", ioctl):
            with self.assertRaisesRegex(ValueError, "wrong mixer gain"):
                with sweep_mixer(Path("card0")) as check:
                    self.assertEqual(volume, [118, 118])
                    volume[1] = 120
                    check()
        self.assertEqual(volume, [108, 108])
