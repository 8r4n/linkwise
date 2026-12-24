"""Silent ALC interlocks, with a fake radio and an in-memory player only."""

import hashlib
import io
import json
from pathlib import Path
import struct
import tempfile
import time
import unittest
import wave
from unittest.mock import patch

from phone_run import authorize, review, start_on_hold
from station import Journal, MUTED, PROBE, SWEEP, sweep_mixer, validate, verify, waveform
from supervisor import Session, run_armed
from test_attended import Fake, Player
from test_phone import pair
from test_sweep import sweep


def probe():
    return dict(sweep(), purpose=PROBE, max_forward_code=1, gain_permille=0,
                rehearsal="a" * 32, approval="silent-check", frame_id="HAABBCCDD")


class SilentAlc(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.j = Journal(Path(tmp.name))
        self.addCleanup(self.j.owner.close)
        self.p = start_on_hold(probe(), self.j.root)
        self.r = Fake(self.p)
        self.a = Player()
        self.s = Session(self.r, self.a, self.j, self.p)
        self.s.mixer_check = lambda observe: observe(1, (118, 118))

    def key(self):
        ticket = self.s.command(dict(op="permit", session=self.s.sid, revision=1))
        self.assertEqual(ticket["max_key_up_ms"], 300)
        self.s.command(dict(op="start", session=self.s.sid, permit=ticket["transmit_permit_id"]))
        self.s.play_at = 0

    def test_restrictions(self):
        authorize(self.p, PROBE)
        for k, v in (("gain_permille", 50), ("power_code", 1), ("max_forward_code", 2),
                     ("max_swr_code", 81), ("release_ms", 501), ("rehearsal", "none")):
            with self.assertRaises(ValueError):
                validate(dict(self.p, **{k: v}))
        with self.assertRaises(ValueError):
            authorize(self.p, SWEEP)
        with self.assertRaisesRegex(ValueError, "phone"):
            run_armed(self.j, self.r, self.p, bytes(516096), console=object())
        self.r.fields["tuner"] = "01"
        with self.assertRaises(ValueError):
            verify(self.r, self.p)
        self.assertFalse(self.r.writes)

    def test_only_zeros(self):
        for nonzero in (0, 1):
            buf = io.BytesIO()
            with wave.open(buf, "wb") as w:
                w.setparams((1, 2, 48000, 0, "NONE", ""))
                w.writeframes(bytes([nonzero]) + bytes(516095))
            data = buf.getvalue()
            p = dict(self.p, sha256=hashlib.sha256(data).hexdigest())
            if nonzero:
                with self.assertRaises(ValueError):
                    waveform(p, data, None)
            else:
                self.assertEqual(waveform(p, data, None), bytes(516096))

    def test_silent_and_unscored(self):
        self.review_unmuted()

    def review_unmuted(self):
        self.key()
        self.r.fields.update(alc="0009", forward="0001")
        for _ in range(5):
            self.s.poll_at = 0
            self.s.tick()
        self.assertEqual(self.s.meters["alc"]["samples"], 2)
        self.assertTrue(self.s.active)
        self.s.deadline = time.monotonic() + 0.05
        self.s.tick()
        self.s.finish()
        self.assertTrue(self.j.completed(self.s.sid))
        self.r.fields.update(alc="0000", forward="0000")
        left, right = pair()
        with left, right:
            right.send(json.dumps(dict(op="review", accept=False, readings=[], quiet=True)).encode())
            review(left, self.j, self.r, self.p["device_sha256"], sweep=True)
            self.assertFalse(json.loads(right.recv(4096))["eligible"])
        self.assertFalse(self.j.latch.exists())
        self.assertFalse(self.a.playing)
        self.assertTrue(self.s.released)
        self.assertEqual(self.r.writes, [True, False, False])

    def test_muted_requires_reviewed_unmuted_control(self):
        p = dict(self.p, purpose=MUTED, rehearsal=self.s.sid, frame_id="H11223344",
                 approval="muted-probe")
        with self.assertRaises(FileNotFoundError):
            self.j.check_prior(p)
        self.review_unmuted()
        self.j.check_prior(p)
        with self.assertRaises(ValueError):
            self.j.check_prior(dict(p, usb_gain=238))
        with self.assertRaises(ValueError):
            authorize(p, PROBE)
        self.j.consume("b" * 32, p)
        with self.assertRaises(ValueError):
            self.j.check_prior(p)

    def test_muted_wrong_switch_prevents_keying(self):
        self.s = Session(self.r, self.a, self.j, dict(self.p, purpose=MUTED))
        self.s.mixer_check = lambda observe: observe(1, (118, 118))
        with self.assertRaisesRegex(ValueError, "mute not verified"):
            self.key()
        self.assertEqual(self.r.writes, [])

    def test_alc_trip(self):
        self.key()
        self.r.fields["alc"] = "0010"
        for _ in range(2):
            self.s.poll_at = 0
            self.s.tick()
        self.assertEqual(self.s.fault, "silent ALC trip")
        self.assertTrue(self.s.released)
        self.assertFalse(self.a.playing)

    def meter_trip(self, field, value):
        self.key()
        self.s.checks = iter([field])
        self.r.fields[field] = value
        with self.assertRaisesRegex(ValueError, field + " trip"):
            self.s.tick()
        self.s.stop("test trip")
        self.assertFalse(self.a.playing)
        self.assertTrue(self.s.released)

    def test_forward_trip(self):
        self.meter_trip("forward", "0002")

    def test_swr_trip(self):
        self.meter_trip("swr", "0081")

    def test_requires_reviewed_lead_in_trip_once(self):
        with self.assertRaises(FileNotFoundError):
            self.j.check_prior(self.p)
        previous = start_on_hold(sweep(), self.j.root)
        first = Session(self.r, self.a, self.j, previous)
        first.mixer_check = self.s.mixer_check
        ticket = first.command(dict(op="permit", session=first.sid, revision=1))
        first.command(dict(op="start", session=first.sid, permit=ticket["transmit_permit_id"]))
        first.checks = iter(["alc"])
        self.r.fields["alc"] = "0009"
        first.tick()
        self.assertEqual(first.fault, "sweep endpoint alc")
        self.r.fields["alc"] = "0000"
        left, right = pair()
        with left, right:
            right.send(json.dumps(dict(op="review", accept=False, readings=[], quiet=True)).encode())
            review(left, self.j, self.r, self.p["device_sha256"], sweep=True)
        p = dict(self.p, rehearsal=first.sid)
        self.j.check_prior(p)
        self.j.consume(self.s.sid, p)
        with self.assertRaises(ValueError):
            self.j.check_prior(p)


class MutedMixer(unittest.TestCase):
    def setUp(self):
        self.values = {3: (1,), 4: (108, 108)}
        self.writes = []
        for target, kw in (("station.open", dict(return_value=io.BytesIO())),
                           ("station.fcntl.ioctl", dict(side_effect=self.ioctl))):
            mock = patch(target, **kw)
            mock.start()
            self.addCleanup(mock.stop)

    def ioctl(self, fd, op, raw):
        num = struct.unpack_from("I", raw)[0]
        if op == 0x40405514:
            return
        fmt = "q" * len(self.values[num])
        if op == 0xC4C85513:
            self.values[num] = struct.unpack_from(fmt, raw, 72)
            self.writes.append((num, self.values[num]))
            return
        self.assertEqual(op, 0xC4C85512)
        name = b"PCM Playback " + (b"Switch" if num == 3 else b"Volume")
        raw[16:16+len(name)] = name
        struct.pack_into(fmt, raw, 72, *self.values[num])

    def test_baseline_lock_never_writes(self):
        with sweep_mixer(Path("card0"), baseline_only=True) as check:
            check()
            self.values[4] = (108, 109)
            with self.assertRaisesRegex(ValueError, "wrong mixer gain"):
                check()
        self.assertEqual(self.writes, [])

    def test_restore_attenuation_before_unmute_on_abort(self):
        with self.assertRaisesRegex(ValueError, "cancel"):
            with sweep_mixer(Path("card0"), muted=True, confirm_rx=lambda: True) as check:
                check()
                self.assertEqual(self.values, {3: (0,), 4: (118, 118)})
                raise ValueError("cancel")
        self.assertEqual(self.writes, [(3, (0,)), (4, (118, 118)), (4, (108, 108)), (3, (1,))])

    def test_no_unmute_without_rx(self):
        with self.assertRaisesRegex(ValueError, "RX unknown"):
            with sweep_mixer(Path("card0"), muted=True, confirm_rx=lambda: False) as check:
                check()
        self.assertEqual(self.values, {3: (0,), 4: (108, 108)})
