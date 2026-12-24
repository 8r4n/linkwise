"""Offline sweep interlocks. No physical radios, mixer or networking."""

import json
import socket
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from phone_run import Operator, authorize, review, start_on_hold
from station import Journal, ONE, SWEEP, sweep_mixer, validate, verify
from supervisor import Session, serve
from test_attended import Fake, Player
from test_phone import manual_profile, pair


def sweep():
    p = dict(manual_profile(), purpose=SWEEP, usb_gain=239, load_watts=50, gain_permille=50)
    del p["dial_hz"]
    return p


def one_count():
    return dict(sweep(), purpose=ONE, lead_ms=120)


class Sweep(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.j = Journal(Path(tmp.name))
        self.addCleanup(self.j.owner.close)
        self.prepare(sweep())

    def prepare(self, request):
        self.p = start_on_hold(request, self.j.root)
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

    def play_one(self):
        self.prepare(one_count())
        self.key()
        self.sample("alc", "0000")
        self.a.first_ns = self.a.progress_ns = time.monotonic_ns()
        self.a.progress = 256

    def test_one_bounds(self):
        authorize(one_count(), ONE)
        with self.assertRaises(ValueError):
            authorize(one_count(), SWEEP)
        for field, value in (("gain_permille", 100), ("lead_ms", 10), ("release_ms", 499),
                             ("power_code", 1), ("usb_gain", 240), ("load_watts", 49),
                             ("rehearsal", "f"*32), ("dial_hz", 7096500)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate(dict(one_count(), **{field: value}))

    def test_one_lead_in(self):
        self.prepare(one_count())
        self.key()
        self.s.play_at = float("inf")
        self.sample("alc", "0001")
        self.assertFalse(self.s.playing or self.s.alc_one_used)
        self.assertEqual(self.s.fault, "sweep endpoint alc")
        self.assertTrue(self.s.released)

    def test_one_play_request_only(self):
        self.prepare(one_count())
        self.key()
        self.sample("alc", "0001")
        self.assertTrue(self.s.playing)
        self.assertFalse(self.s.alc_one_used)
        self.assertEqual(self.s.fault, "sweep endpoint alc")
        self.assertTrue(self.s.released)

    def test_one_completes_with_single_count(self):
        self.play_one()
        self.sample("alc", "0001")
        self.sample("forward", "0001")
        self.sample("swr", "0000")
        self.sample("alc", "0000")
        self.a.finished = True
        self.s.tick()
        self.s.finish()
        self.assertTrue(self.j.completed(self.s.sid))
        self.assertEqual(self.s.status()["meters"]["alc"]["peak"], 1)
        self.assertTrue(self.s.released and self.s.audio_complete)
        self.assertEqual(sum(e["event"] == "rx" for e in self.s.events), 3)

    def test_one_swr_trip(self):
        self.play_one()
        self.sample("alc", "0001")
        self.r.fields["swr"] = "0022"
        self.s.checks = iter(["swr"])
        self.s.poll_at = 0
        local, remote = pair()
        a, b = socket.socketpair()
        with local, remote, a, b:
            remote.send(repr(time.monotonic()).encode())
            b.shutdown(socket.SHUT_WR)
            serve(a, self.s, operator=Operator(local))
        self.assertEqual(self.s.fault, "swr trip")
        self.assertTrue(self.s.released and self.a.stopped)

    def test_one_nonconsecutive(self):
        self.play_one()
        self.sample("alc", "0001")
        self.assertTrue(self.s.active)
        self.sample("alc", "0000")
        self.sample("alc", "0001")
        self.assertEqual(self.s.fault, "sweep endpoint alc")
        used = [e for e in self.s.events if e["event"] == "alc_one_used"]
        self.assertEqual([e["frames"] for e in used], [256])
        self.assertTrue(self.s.released and self.a.stopped)

    def test_one_higher(self):
        self.play_one()
        self.sample("alc", "0002")
        self.assertEqual(self.s.fault, "sweep endpoint alc")
        self.assertFalse(self.s.alc_one_used)
        self.assertTrue(self.s.released and self.a.stopped)

    def test_one_forward(self):
        self.play_one()
        self.sample("alc", "0001")
        self.sample("forward", "0002")
        self.assertEqual(self.s.fault, "sweep endpoint forward")
        self.assertTrue(self.s.released and self.a.stopped)

    def test_one_cannot_advance_even_without_alc(self):
        self.play_one()
        for field in ("alc", "forward", "swr"):
            self.sample(field, "0000")
        self.a.finished = True
        self.s.tick()
        self.s.finish()
        self.assertTrue(self.j.completed(self.s.sid))
        a, b = pair()
        with a, b:
            b.send(json.dumps(dict(op="review", accept=False, readings=[], quiet=True)).encode())
            review(a, self.j, self.r, self.p["device_sha256"], sweep=True)
            self.assertFalse(json.loads(b.recv(4096))["eligible"])
        following = dict(sweep(), gain_permille=100, lead_ms=120, rehearsal=self.s.sid,
                         frame_id="H11223344", approval="step2")
        with self.assertRaisesRegex(ValueError, "prior sweep"):
            self.j.check_prior(following)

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
