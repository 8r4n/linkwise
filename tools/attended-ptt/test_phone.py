"""No radio devices. Socket tests use only in-process fake operators and radios."""

import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from client import Client
from phone import Hold, Panel, GAP
from phone_run import Operator, bench, review, report, operate
from station import Journal
from supervisor import Session, serve, run_armed
from test_attended import Fake, Player, fixture


def profile():
    return dict(fixture(), power_code=0, gain_permille=100)


def reception_profile():
    p = dict(profile(), purpose="reception-check", dial_hz=7098500)
    for k in ("calibration", "analyzer_floor", "power_calibration", "meter_watts", "load_watts"):
        del p[k]
    return p


def pair():
    return socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)


def manual_profile():
    p = dict(reception_profile(), start="operator-start")
    del p["from_s"], p["until_s"]
    return p


def nominal_forty():
    p = dict(manual_profile(), dial_hz=7096500, nominal_percent=40, power_code=102,
             gain_permille=800, power_basis="setting-only", usb_gain=239,
             max_forward_code=83, max_swr_code=80, lead_ms=100, release_ms=500)
    del p["max_watts"]
    return p


def reduced_quarter():
    return dict(nominal_forty(), dial_hz=14113500, max_forward_code=95,
                power_code=63, nominal_percent=25, gain_permille=600)


class Transport(unittest.IsolatedAsyncioTestCase):
    async def test_slow_receiver_poll_keeps_one_notice_and_the_hold(self):
        import asyncio
        from phone_http import Handset

        handset = Handset(("127.0.0.1", 1), "test")
        notice = json.dumps({"op": "waiting"})
        for _ in range(70):
            await handset.send(notice)
        self.assertEqual(handset.outgoing.qsize(), 1)
        hold = json.dumps({"op": "hold"})
        await handset.send(hold)
        with self.assertRaises(asyncio.QueueFull):
            await handset.send(json.dumps({"op": "heartbeat"}))
        self.assertEqual(handset.outgoing.get_nowait(), notice)
        self.assertEqual(handset.outgoing.get_nowait(), hold)
        self.assertTrue(handset.incoming.empty())
        await handset.send(notice)
        self.assertEqual(handset.outgoing.get_nowait(), notice)

    async def test_no_prepress_heartbeat(self):
        from phone_run import wait_for_press
        import asyncio

        p = manual_profile()

        class Slow:
            n = 0

            async def recv(self):
                self.n += 1
                if self.n < 8:
                    raise asyncio.TimeoutError()
                return '{"op":"press"}'

        with patch("phone_run.live_capture") as capture:
            device = Slow()
            await wait_for_press(device, p, Path("."))
            self.assertEqual(device.n, 8)
            self.assertEqual(capture.call_count, 9)

    async def test_idle_phone_requests_no_ptt(self):
        from phone_run import prepare_receiver, start_on_hold
        from station import validate

        p = manual_profile()
        validate(p)
        with self.assertRaises(ValueError):
            validate(dict(p, from_s=1, until_s=50))
        with self.assertRaises(ValueError):
            validate(dict(p, purpose="field-frame"))
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / ("live-" + p["frame_id"])
            req = root / ("listen-" + p["frame_id"])

            class Peer:
                async def send(self, value):
                    self.last = json.loads(value)

                async def recv(self):
                    self.before = req.exists()
                    return '{"op":"prepare"}'

            peer = Peer()
            state = dict(stamp=time.monotonic(), approval=p["approval"], dial_hz=p["dial_hz"])
            for wrong in (
                dict(state, stamp=0),
                dict(state, approval="wrong"),
                dict(state, dial_hz=1),
            ):
                path.write_text(json.dumps(wrong))
                with self.assertRaises(ValueError):
                    start_on_hold(p, root)
            path.write_text(json.dumps(state))
            await prepare_receiver(peer, p, root)
            self.assertFalse(peer.before)
            self.assertTrue(req.exists())
            self.assertEqual(peer.last["op"], "standby")
            q = start_on_hold(p, root)
            self.assertEqual(q["until_s"] - q["from_s"], 30)
            self.assertNotIn("until_s", p)
            self.assertNotIn("start", q)
            with self.assertRaises(ValueError):
                start_on_hold(q, root)
            self.assertFalse((root / "LOCKOUT").exists())

    async def test_hosts_origins_and_page(self):
        panel = Panel("127.0.0.1", 8743, "practice")
        head = {"Host": panel.host, "Origin": panel.origin}
        from phone_http import Gateway

        gateway = Gateway(panel)
        for wrong in (dict(head, Origin="https://other"), dict(head, Host="invalid"), {}):
            with self.assertRaises(ValueError):
                await gateway.post(
                    ("127.0.0.1", 1),
                    {**wrong, "Content-Type": "application/json", "X-Linkwise": "0" * 48},
                    b"{}",
                )
        status, headers, page = await panel.page("/", head)
        self.assertEqual(status, 200)
        self.assertNotIn(panel.code.encode(), page)
        self.assertIn("frame-ancestors 'none'", dict(headers)["Content-Security-Policy"])
        panel.claimed = True
        self.assertGreaterEqual((await panel.page("/", head))[0], 400)

    async def test_no_old_browser_for_antenna(self):
        panel = Panel("127.0.0.1", 8743, "reception-check")

        class Peer:
            remote_address = ("127.0.0.1", 1)

            async def recv(self):
                return json.dumps(dict(op="pair", code=panel.code))

        await panel.handle(Peer())
        self.assertFalse(panel.claimed)

    async def test_one_count_requires_updated_page(self):
        panel = Panel("127.0.0.1", 8743, "dummy-alc-one")
        message = dict(op="pair", code=panel.code, ui="operator-v3", sweep=1, silentAlc=1, mutedAlc=1)

        class Peer:
            remote_address = ("127.0.0.1", 1)

            async def recv(self):
                return json.dumps(message)

        peer = Peer()
        with patch("phone_run.operate") as operate:
            await panel.handle(peer)
            self.assertFalse(panel.claimed)
            operate.assert_not_awaited()
            message["alcOne"] = 1
            await panel.handle(peer)
            operate.assert_awaited_once_with(peer, "dummy-alc-one")

    async def test_one_pair_only(self):
        panel = Panel("127.0.0.1", 8743, "practice")

        class Peer:
            remote_address = ("127.0.0.1", 1)
            code = "wrong"

            async def recv(self):
                return json.dumps(dict(op="pair", code=self.code))

        w = Peer()
        with patch("phone.practice") as dry:
            await panel.handle(w)
            self.assertFalse(panel.claimed)
            w.code = panel.code
            await panel.handle(w)
            await panel.handle(w)
            dry.assert_awaited_once()
        self.assertTrue(panel.done.is_set())

    async def test_lock_after_failed_attempts(self):
        panel = Panel("127.0.0.1", 8743, "practice")

        class Peer:
            remote_address = ("127.0.0.1", 1)

            async def recv(self):
                return '{"op":"pair","code":"wrong"}'

        for _ in range(4):
            await panel.handle(Peer())
        self.assertTrue(panel.done.is_set())
        self.assertFalse(panel.claimed)


class Control(unittest.TestCase):
    def setUp(self):
        self.p = profile()
        self.r = Fake(self.p)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.j = Journal(Path(tmp.name))
        self.addCleanup(self.j.owner.close)
        self.s = Session(self.r, None, self.j, self.p)
        self.local, self.remote = pair()
        self.addCleanup(self.local.close)
        self.addCleanup(self.remote.close)
        self.op = Operator(self.local)

    def test_advance_pairing(self):
        from phone import consume_pairing

        path = self.j.root / "pair"
        code = "b" * 16
        path.write_text(code)
        path.chmod(0o644)
        with self.assertRaises(ValueError):
            consume_pairing(path, "reception-check")
        path.chmod(0o600)
        with self.assertRaises(ValueError):
            consume_pairing(path, "dummy-silent")
        os.utime(path, (1, 1))
        with self.assertRaises(ValueError):
            consume_pairing(path, "reception-check")
        os.utime(path, None)
        self.assertEqual(consume_pairing(path, "reception-check"), code)
        self.assertFalse(path.exists())

    def test_held_and_cancel(self):
        h = Hold()
        for n in range(20):
            t = n / 10
            out = h.observe(str(n), dict(op="heartbeat", challenge=str(n), held=True), t, t + 0.01)
            self.assertEqual(out, n >= 15)
        with self.assertRaises(ValueError):
            h.observe("X", dict(op="heartbeat", challenge="X", held=False), 2, 2.01)

    def test_no_late_or_replayed_arm(self):
        for challenge, t in (("old", 0.1), ("fresh", GAP + 0.01)):
            h = Hold()
            self.assertFalse(
                h.observe("old", dict(op="heartbeat", challenge="old", held=True), 0, 0.01)
            )
            with self.assertRaises(ValueError):
                h.observe(
                    "fresh", dict(op="heartbeat", challenge=challenge, held=True), t, t + 0.01
                )

    def test_bench_only(self):
        bench(self.p, "dummy-silent")
        for k, v in [
            ("power_code", 1),
            ("purpose", "field-frame"),
            ("release_ms", 501),
            ("max_forward_code", 84),
            ("max_swr_code", 81),
            ("gain_permille", 101),
        ]:
            with self.subTest(k=k), self.assertRaises(ValueError):
                bench(dict(self.p, **{k: v}), "dummy-silent")

    def test_unscored_limits_and_separation(self):
        from phone_run import authorize, summary
        from station import CHECK, verify

        p = reception_profile()
        authorize(p, CHECK)
        self.j.check_prior(p)
        self.assertIn("7.100000", summary(p))
        for k, v in (
            ("power_code", 1),
            ("release_ms", 501),
            ("max_swr_code", 81),
            ("max_forward_code", 84),
            ("gain_permille", 101),
            ("max_watts", 26),
            ("rehearsal", "a" * 32),
            ("meter_watts", 10),
        ):
            with self.subTest(k=k), self.assertRaises(ValueError):
                authorize(dict(p, **{k: v}), CHECK)
        for stage in ("dummy-silent", "dummy-frame", "field-frame"):
            with self.assertRaises(ValueError):
                authorize(p, stage)
            with self.assertRaises(ValueError):
                authorize(dict(self.p, purpose=stage), CHECK)
        with self.assertRaises(ValueError):
            run_armed(self.j, self.r, p, b"", console=object())
        with self.assertRaises(ValueError):
            verify(self.r, p)
        self.r.fields["tuner"] = "01"
        verify(self.r, p)
        self.r.fields["forward"] = "0001"
        with self.assertRaises(ValueError):
            verify(self.r, p)
        self.assertEqual(self.r.writes, [])

    def test_twenty_percent_reception(self):
        self.check_baseline_reception(200)

    def test_forty_percent_reception(self):
        self.check_baseline_reception(400)

    def test_eighty_percent_reception(self):
        self.check_baseline_reception(800)

    def check_baseline_reception(self, gain):
        from phone_run import authorize, summary, start_on_hold
        from station import CHECK, expected
        from supervisor import prepare

        p = dict(manual_profile(), dial_hz=7096500, usb_gain=239, gain_permille=gain)
        authorize(p, CHECK)
        self.assertIn(f"Audio {gain // 10}% · USB level 239", summary(p))
        for key, bad in [("gain_permille", 101), ("gain_permille", 199),
                         ("gain_permille", 201), ("gain_permille", 300),
                         ("gain_permille", 399), ("gain_permille", 401),
                         ("gain_permille", 799), ("gain_permille", 801),
                         ("dial_hz", 7098500), ("usb_gain", 240)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                authorize(dict(p, **{key: bad}), CHECK)
        with self.assertRaises(ValueError):
            authorize(dict(p, nominal_percent=25, power_code=63), CHECK)
        with patch("phone_run.live_capture") as capture:
            bounded = start_on_hold(p, self.j.root)
            capture.assert_called_once_with(p, self.j.root)
        with patch("supervisor.trusted"), patch("supervisor.PROFILE") as profile:
            profile.read_text.return_value = json.dumps(bounded)
            with self.assertRaisesRegex(ValueError, "operator start"):
                prepare(self.j, self.r, p["device_sha256"])
        self.r.fields.update(expected(p), tuner="01")
        s = Session(self.r, Player(), self.j, bounded)
        permit = s.command(dict(op="permit", session=s.sid, revision=1))
        s.mixer_check = lambda observe: observe(1, (118, 118))
        with self.assertRaisesRegex(ValueError, "reception mixer changed"):
            s.command(dict(op="start", session=s.sid, permit=permit["transmit_permit_id"]))
        self.assertEqual(self.r.writes, [])

    def test_nominal_forty_is_bound_to_one_operator_profile(self):
        from phone_run import authorize, summary, start_on_hold
        from station import CHECK, expected, verify, requires_baseline_mixer
        from supervisor import prepare

        p = nominal_forty()
        authorize(p, CHECK)
        self.assertTrue(requires_baseline_mixer(p))
        self.assertEqual(expected(p)["power"], "0102")
        self.assertIn("Nominal 40% RF · watts unmeasured", summary(p))
        self.assertIn("Audio 80% · USB level 239", summary(p))
        self.assertNotIn("W limit", summary(p))
        higher = dict(p, max_forward_code=95)
        authorize(higher, CHECK)
        self.assertIn("Raw trips above 95 forward / 80 SWR", summary(higher))
        with patch("phone_run.live_capture"):
            self.assertEqual(start_on_hold(higher, self.j.root)["max_forward_code"], 95)
        for other in (dict(higher, gain_permille=400), dict(higher, usb_gain=238),
                      dict(higher, max_swr_code=81), dict(higher, release_ms=501),
                      dict(manual_profile(), max_forward_code=95)):
            with self.assertRaises(ValueError):
                authorize(other, CHECK)
        for key, bad in [
            ("gain_permille", 50), ("gain_permille", 799), ("gain_permille", 801),
            ("dial_hz", 7098500), ("power_basis", "watts"), ("max_watts", 25),
            ("power_code", 0), ("power_code", 63), ("power_code", 103),
            ("nominal_percent", 39), ("nominal_percent", 40.0), ("usb_gain", 238),
            ("lead_ms", 99), ("release_ms", 501), ("max_forward_code", 84),
            ("max_forward_code", 94), ("max_forward_code", 96),
            ("max_swr_code", 81), ("swr_hundredths", 301), ("purpose", "dummy-sweep"),
        ]:
            with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                authorize(dict(p, **{key: bad}), CHECK)
        for missing in ("power_basis", "nominal_percent", "max_forward_code"):
            with self.assertRaises(ValueError):
                authorize({k: v for k, v in p.items() if k != missing}, CHECK)
        with self.assertRaises(FileNotFoundError):
            start_on_hold(p, self.j.root)
        with patch("phone_run.live_capture"):
            bounded = start_on_hold(p, self.j.root)
        with patch("supervisor.trusted"), patch("supervisor.PROFILE") as profile:
            profile.read_text.return_value = json.dumps(bounded)
            with self.assertRaisesRegex(ValueError, "operator start"):
                prepare(self.j, self.r, p["device_sha256"])
        self.r.fields.update(expected(p), tuner="01")
        verify(self.r, p)
        self.r.fields["power"] = "0103"
        with self.assertRaisesRegex(ValueError, "wrong power"):
            verify(self.r, p)
        self.assertEqual(self.r.writes, [])

    def test_forty_meter_quarter(self):
        self.check_reduced_quarter(7096500, "7.096500 MHz USB · 7.098000 MHz center")

    def test_twenty_meter_quarter(self):
        self.check_reduced_quarter(14113500, "14.113500 MHz USB · 14.115000 MHz center")

    def check_reduced_quarter(self, dial, label):
        from phone_run import authorize, start_on_hold, summary
        from station import CHECK, expected, requires_baseline_mixer, verify

        p = dict(reduced_quarter(), dial_hz=dial)
        authorize(p, CHECK)
        self.assertTrue(requires_baseline_mixer(p))
        self.assertEqual(expected(p)["power"], "0063")
        panel = summary(p)
        for text in ("Nominal 25% RF · watts unmeasured", "Audio 60% · USB level 239",
                     label, "−20 dB mixer",
                     "Raw trips above 95 forward / 80 SWR", "raw 120", "RX ≤ 500 ms"):
            self.assertIn(text, panel)
        self.assertNotIn("W limit", panel)
        with self.assertRaises(FileNotFoundError):
            start_on_hold(p, self.j.root)
        with patch("phone_run.live_capture") as capture:
            self.assertEqual(start_on_hold(p, self.j.root)["power_code"], 63)
            capture.assert_called_once_with(p, self.j.root)
        self.r.fields.update(expected(p), tuner="01")
        verify(self.r, p)
        self.r.fields["power"] = "0102"
        with self.assertRaisesRegex(ValueError, "wrong power"):
            verify(self.r, p)
        self.assertFalse(self.r.writes)
        for key, value in (("gain_permille", 599), ("gain_permille", 601), ("gain_permille", 800),
                           ("gain_permille", 50), ("nominal_percent", 40), ("power_code", 64),
                           ("power_code", 102), ("max_watts", 25), ("power_basis", "watts"),
                           ("dial_hz", 14105000), ("dial_hz", 7098000), ("dial_hz", 7098500),
                           ("max_forward_code", 96), ("max_swr_code", 81), ("usb_gain", 238),
                           ("release_ms", 501), ("lead_ms", 99)):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                authorize(dict(p, **{key: value}), CHECK)

    def test_twenty_meter_reduced(self):
        from phone_run import authorize, summary, start_on_hold
        from station import CHECK, requires_baseline_mixer

        p = dict(nominal_forty(), dial_hz=14113500, max_forward_code=95, gain_permille=600)
        authorize(p, CHECK)
        self.assertTrue(requires_baseline_mixer(p))
        for line in ("14.113500 MHz USB · 14.115000 MHz center", "Audio 60% · USB level 239",
                     "Nominal 40% RF", "Raw trips above 95 forward / 80 SWR", "raw 120"):
            self.assertIn(line, summary(p))
        with patch("phone_run.live_capture") as capture:
            bounded = start_on_hold(p, self.j.root)
            capture.assert_called_once_with(p, self.j.root)
            self.assertEqual(bounded["gain_permille"], 600)
        for bad in (dict(p, dial_hz=14105000), dict(p, dial_hz=7096500), dict(p, dial_hz=7098500),
                    dict(p, gain_permille=599), dict(p, gain_permille=601), dict(p, usb_gain=238),
                    dict(p, max_forward_code=96), dict(p, max_swr_code=81), dict(p, release_ms=501),
                    dict(manual_profile(), dial_hz=7096500, gain_permille=600, usb_gain=239)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                authorize(bad, CHECK)

    def test_twenty_meter_comparison(self):
        from phone_run import authorize, summary, start_on_hold
        from station import CHECK, expected, verify, requires_baseline_mixer

        p = dict(nominal_forty(), dial_hz=14113500, max_forward_code=95)
        authorize(p, CHECK)
        self.assertTrue(requires_baseline_mixer(p))
        self.assertEqual(expected(p)["frequency"], "0035111400")
        self.assertIn("14.113500 MHz USB · 14.115000 MHz center", summary(p))
        with patch("phone_run.live_capture"):
            self.assertEqual(start_on_hold(p, self.j.root)["dial_hz"], 14113500)
        original = dict(p, dial_hz=14105000)
        authorize(original, CHECK)
        self.assertEqual(expected(original)["frequency"], "0050101400")
        self.assertIn("14.105000 MHz USB · 14.106500 MHz center", summary(original))
        low = dict(manual_profile(), dial_hz=14113500)
        for bad in (low, dict(low, dial_hz=14105000), dict(low, gain_permille=800, usb_gain=239),
                    dict(low, power_code=63, nominal_percent=25, gain_permille=50),
                    dict(p, dial_hz=14113501), dict(p, dial_hz=14105001),
                    dict(p, dial_hz=14115000), dict(p, max_forward_code=96),
                    dict(p, gain_permille=400), dict(p, usb_gain=238)):
            with self.assertRaises(ValueError):
                authorize(bad, CHECK)
        self.r.fields.update(expected(nominal_forty()), tuner="01")
        with self.assertRaisesRegex(ValueError, "wrong frequency"):
            verify(self.r, p)
        self.r.fields.update(expected(p))
        verify(self.r, p)
        self.assertFalse(self.r.writes)

    def test_nominal_quarter_power_requires_explicit_setting(self):
        from phone_run import authorize, summary
        from station import CHECK, expected, validate, verify

        p = dict(
            manual_profile(), nominal_percent=25, power_code=63, dial_hz=7096500, gain_permille=50
        )
        validate(p)
        self.assertEqual(expected(p)["power"], "0063")
        self.assertIn("Nominal 25%", summary(p))
        self.assertIn("watts unverified", summary(p))
        fake = Fake(p)
        fake.fields["tuner"] = "01"
        verify(fake, p)
        fake.fields["power"] = "0064"
        with self.assertRaises(ValueError):
            verify(fake, p)
        for k, v in [
            ("power_code", 64),
            ("nominal_percent", 24),
            ("dial_hz", 7098500),
            ("max_watts", 20),
            ("gain_permille", 51),
            ("max_forward_code", 84),
            ("max_swr_code", 81),
        ]:
            with self.subTest(k=k), self.assertRaises(ValueError):
                authorize(dict(p, **{k: v}), CHECK)
        del p["nominal_percent"]
        with self.assertRaises(ValueError):
            validate(p)
        self.assertEqual(fake.writes, [])

    def test_profile_binds_antenna_dial(self):
        from station import CHECK, validate, verify, expected
        from phone_run import summary
        from client import Client

        p = dict(reception_profile(), dial_hz=7096500)
        validate(p)
        self.assertEqual(expected(p)["frequency"], "0065090700")
        self.assertIn("7.096500 MHz USB · 7.098000 MHz center", summary(p))
        self.r.fields["tuner"] = "01"
        with self.assertRaises(ValueError):
            verify(self.r, p)
        self.r.fields.update(expected(p))
        verify(self.r, p)
        for invalid in (
            dict(self.p, dial_hz=7096500),
            dict(p, dial_hz=7096501),
            dict(p, dial_hz=True),
        ):
            with self.assertRaises(ValueError):
                validate(invalid)
        client = Client.__new__(Client)
        with patch.object(client, "call") as call:
            call.side_effect = [
                {"attended": dict(p, phase="armed")},
                dict(ptt_asserted=False, frequency_hz=7098500, mode="USB"),
            ]
            with self.assertRaisesRegex(ValueError, "preflight mismatch"):
                client.start(p["frame_id"], CHECK, p["sha256"], p["dial_hz"])
            self.assertEqual(call.call_count, 2)
        self.assertFalse(self.r.writes)

    def test_check_review_cannot_qualify(self):
        p = reception_profile()
        self.j.consume(self.s.sid, p)
        self.s.p = p
        self.s.audio_complete = True
        self.s.stop()
        self.s.finish()
        self.assertTrue(self.j.completed(self.s.sid))
        self.remote.send(
            json.dumps(dict(op="review", quiet=True, accept=True, readings=[0, 0, 0])).encode()
        )
        with self.assertRaises(ValueError):
            review(self.local, self.j, self.r, p["device_sha256"], reception=True)
        self.assertTrue(self.j.latch.exists())
        self.assertFalse(json.loads(self.remote.recv(2048))["eligible"])
        with self.assertRaises(ValueError):
            review(self.local, self.j, self.r, p["device_sha256"])
        self.remote.send(
            json.dumps(dict(op="review", quiet=True, accept=False, readings=[])).encode()
        )
        review(self.local, self.j, self.r, p["device_sha256"], reception=True)
        result = json.loads((self.j.root / ("review-" + self.s.sid)).read_text())
        self.assertFalse(result["accepted"])
        self.assertIsNone(result["operator_rf_quiet"])
        self.assertFalse(result["rf_verified"])
        self.assertFalse(self.j.latch.exists())
        with self.assertRaises(ValueError):
            self.j.check_prior(dict(self.p, purpose="field-frame", rehearsal=self.s.sid))

    def test_check_alc_guard(self):
        p = reception_profile()
        self.r.fields["tuner"] = "01"
        s = Session(self.r, Player(), self.j, p)
        self.r.fields["alc"] = "0001"
        with self.assertRaisesRegex(ValueError, "idle meters"):
            s.command(dict(op="permit", session=s.sid, revision=1))
        self.assertEqual(self.r.writes, [])
        self.r.fields["alc"] = "0000"
        permit = s.command(dict(op="permit", session=s.sid, revision=1))
        s.command(dict(op="start", session=s.sid, permit=permit["transmit_permit_id"]))
        s.checks = iter(["alc", "alc"])
        self.r.fields["alc"] = "0119"
        s.tick()
        self.assertTrue(s.active)
        self.r.fields["alc"] = "0120"
        s.poll_at = 0
        s.tick()
        self.assertEqual(s.fault, "reception ALC trip")
        self.assertTrue(s.released)
        self.assertEqual(self.r.writes, [True, False])

    def test_check_meter_trip(self):
        p = reception_profile()
        self.r.fields["tuner"] = "01"
        s = Session(self.r, Player(), self.j, p)
        permit = s.command(dict(op="permit", session=s.sid, revision=1))
        s.command(dict(op="start", session=s.sid, permit=permit["transmit_permit_id"]))
        self.r.fields["swr"] = "0081"
        s.checks = iter(["swr"])
        self.remote.send(repr(time.monotonic()).encode())
        a, b = socket.socketpair()
        with a, b:
            b.shutdown(socket.SHUT_WR)
            serve(a, s, operator=self.op)
        self.assertIn("swr trip", s.fault)
        self.assertTrue(s.released)
        self.assertEqual(self.r.writes, [True, False])

    def test_early_pairing_cannot_advance_window(self):
        from phone_run import wait_window

        now = time.time()
        wait_window(self.local, self.p)
        for moment in (now + 60, now - 55):
            with self.assertRaises(ValueError):
                wait_window(self.local, dict(self.p, from_s=moment, until_s=moment + 60))
        self.remote.close()
        with self.assertRaises(ValueError):
            wait_window(self.local, dict(self.p, from_s=now + 10))
        self.assertFalse(self.r.writes)

    def test_expired_lease(self):
        self.remote.send(repr(time.monotonic() - 1).encode())
        with self.assertRaises(ValueError):
            self.op.check()

    def test_closed_before_assertion(self):
        self.remote.close()
        with self.assertRaises(ValueError):
            run_armed(self.j, self.r, self.p, b"", operator=self.op)
        self.assertEqual(self.r.writes, [])

    def test_dropped_hold_releases_mcp_session(self):
        permit = self.s.command(dict(op="permit", session=self.s.sid, revision=1))
        self.s.command(dict(op="start", session=self.s.sid, permit=permit["transmit_permit_id"]))
        self.remote.close()
        a, b = socket.socketpair()
        with a, b, self.assertRaises(ValueError):
            serve(a, self.s, operator=self.op)
        self.assertEqual(self.r.writes, [True, False])
        self.assertTrue(self.s.released)
        self.assertFalse(self.j.completed(self.s.sid))
        self.assertTrue(self.j.latch.exists())

    def test_meter_trip_reports_fault_without_losing_review(self):
        permit = self.s.command(dict(op="permit", session=self.s.sid, revision=1))
        self.s.command(dict(op="start", session=self.s.sid, permit=permit["transmit_permit_id"]))
        self.r.fields["forward"] = "0001"
        self.s.checks = iter(["forward"])
        self.remote.send(repr(time.monotonic()).encode())
        a, b = socket.socketpair()
        with a, b:
            b.sendall(b'{"op":"status"}\n')
            b.shutdown(socket.SHUT_WR)
            serve(a, self.s, operator=self.op)
            status = json.loads(b.recv(2048))["data"]
        self.assertEqual(status["phase"], "faulted")
        self.assertTrue(status["ptt_released"])
        self.assertTrue(self.j.latch.exists())
        self.assertFalse(self.j.completed(self.s.sid))
        self.remote.send(
            json.dumps(dict(op="review", quiet=True, accept=False, readings=[])).encode()
        )
        review(self.local, self.j, self.r, self.p["device_sha256"])
        info = json.loads(self.remote.recv(2048))
        self.assertIn("unexpected forward", info["detail"])
        self.assertFalse(info["eligible"])
        self.assertFalse(json.loads(self.remote.recv(2048))["accepted"])
        self.assertEqual(self.r.writes, [True, False, False])

    def test_no_recovery_without_measurements(self):
        self.j.consume(self.s.sid, self.p)
        self.remote.send(
            json.dumps(
                dict(op="review", quiet=True, accept=True, observed=True, readings=[0, 0, 0])
            ).encode()
        )
        with self.assertRaises(ValueError):
            review(self.local, self.j, self.r, self.p["device_sha256"])
        self.assertTrue(self.j.latch.exists())
        self.assertEqual(self.r.writes, [False])

    @unittest.skipUnless(os.getenv("ATTENDED_TEST_BINARY"), "set ATTENDED_TEST_BINARY")
    def test_mcp_handshake_and_review(self):
        import supervisor
        from concurrent.futures import ThreadPoolExecutor

        modem = Path(os.environ["ATTENDED_TEST_BINARY"]).resolve()
        finished = threading.Event()

        def pulse():
            while not finished.is_set():
                self.remote.send(repr(time.monotonic()).encode())
                finished.wait(0.05)

        def client():
            c = Client(modem, self.j.root / "operator.sock", self.j.root / "audit")
            try:
                c.initialize()
                return c.monitor(c.start(self.p["frame_id"], self.p["purpose"], self.p["sha256"]))
            finally:
                c.close()

        with ThreadPoolExecutor(2) as pool:

            def start(_):
                self.future = pool.submit(client)

            self.op.start_client = start
            self.remote.send(repr(time.monotonic()).encode())
            pool.submit(pulse)
            try:
                with patch.multiple(
                    supervisor, ROOT=self.j.root, MODEM=modem, Audio=lambda _: Player()
                ), patch("signal.signal"):
                    s = run_armed(self.j, self.r, self.p, b"", operator=self.op)
            finally:
                finished.set()
            self.assertTrue(self.future.result()["ptt_released"])
        self.assertTrue(self.j.completed(s.sid))
        self.remote.send(
            json.dumps(
                dict(op="review", quiet=True, accept=True, observed=True, readings=[0, 0, 0])
            ).encode()
        )
        review(self.local, self.j, self.r, self.p["device_sha256"])
        self.assertFalse(self.j.latch.exists())
        self.assertEqual(self.r.writes, [True, False, False])
        self.j.check_prior(dict(self.p, purpose="dummy-frame", rehearsal=s.sid))


def simulated_worker(sock, action):
    """Only exercise the web-to-worker framing, with no radio code."""
    with sock:
        sock.settimeout(4)
        report(sock, phase="ready", purpose=action, detail="offline")
        stamp = float(sock.recv(64))
        if not 0 <= time.monotonic() - stamp < GAP:
            raise ValueError("late")
        report(sock, phase="review", eligible=True, detail="offline", trace="silence")
        data = json.loads(sock.recv(1024))
        if data["op"] != "review":
            raise ValueError("review required")
        report(sock, phase="done", accepted=data["accept"])


class Handoff(unittest.IsolatedAsyncioTestCase):
    async def test_hold_and_review_over_worker_socket(self):
        class Peer:
            phases = []

            async def send(self, payload):
                self.last = json.loads(payload)
                self.phases.append(self.last["op"])

            async def recv(self):
                if self.last["op"] == "review":
                    return json.dumps(
                        dict(
                            op="review", quiet=True, observed=True, accept=True, readings=[0, 0, 0]
                        )
                    )
                return json.dumps(dict(op="heartbeat", challenge=self.last["challenge"], held=True))

        peer = Peer()
        with patch("phone_run.worker", simulated_worker):
            await operate(peer, "dummy-silent")
        self.assertEqual(peer.phases[:2], ["waiting", "hold"])
        self.assertGreater(peer.phases.count("heartbeat"), 10)
        self.assertEqual(peer.phases[-2:], ["review", "end"])


class BrowserLink(unittest.IsolatedAsyncioTestCase):
    async def test_authenticated_post_and_stop(self):
        from phone_http import Gateway

        panel = Panel("127.0.0.1", 8743, "practice")
        g = Gateway(panel)
        peer = ("127.0.0.1", 1000)
        headers = {
            "Host": panel.host,
            "Origin": panel.origin,
            "Content-Type": "application/json",
            "X-Linkwise": "1" * 48,
        }

        async def send_msg(payload, source=peer, hdr=headers):
            return json.loads(await g.post(source, hdr, json.dumps(payload).encode()))

        pair_msg = dict(op="pair", code=panel.code)
        view = await send_msg(pair_msg)
        self.assertEqual(view["mode"], "NO RF")
        with self.assertRaises(ValueError):
            await send_msg(pair_msg)
        with self.assertRaises(ValueError):
            await send_msg(dict(op="pull"), ("127.0.0.2", 1000))
        with self.assertRaises(ValueError):
            await send_msg(dict(op="pull"), hdr={**headers, "X-Linkwise": "0" * 48})
        ch = await send_msg(dict(op="pull"))
        self.assertEqual(ch["op"], "heartbeat")
        self.assertEqual((await send_msg(dict(op="stop")))["op"], "end")
        await panel.done.wait()
        self.assertFalse(panel.success)
