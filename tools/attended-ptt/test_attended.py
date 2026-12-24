"""Virtual radios and synthetic meter codes only. No device discovery or playback."""

import contextlib
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import tempfile
import threading
import time
import tty
import unittest
from unittest.mock import Mock, patch

from ic7200 import Radio
from station import Journal, expected, validate
from supervisor import Session, serve


def fixture():
    now = int(time.time())
    return dict(
        approval="fixture",
        calibration="test",
        frame_id="H12345ABC",
        power_calibration="test",
        analyzer_floor="test",
        rehearsal="none",
        device_sha256="0" * 64,
        sha256="1" * 64,
        purpose="dummy-silent",
        power_code=9,
        usb_gain=10,
        max_forward_code=60,
        max_swr_code=21,
        max_watts=25,
        swr_hundredths=300,
        release_ms=500,
        lead_ms=40,
        gain_permille=250,
        meter_watts=30,
        load_watts=30,
        from_s=now - 1,
        until_s=now + 49,
    )


class Fake:
    def __init__(self, p):
        self.fields = dict(expected(p), split="00", tuner="00", forward="0000", swr="0000", alc="0000")
        self.tx = self.stuck = self.lost_ack = False
        self.writes = []
        self.reads = 0

    def read(self, name):
        return ("01" if self.tx else "00") if name == "ptt" else self.fields[name]

    def asserted(self):
        self.reads += 1
        return self.tx

    def drive(self, on):
        self.writes.append(on)
        self.tx = on or self.stuck
        if on and self.lost_ack:
            raise TimeoutError("lost reply")


class Player:
    def __init__(self):
        self.child = self
        self.stopped = self.playing = self.finished = False

    def poll(self):
        return None

    def start(self):
        self.playing = True

    def complete(self):
        return self.finished

    def abort(self):
        self.stopped = True

    def closed(self):
        return self.stopped


class SessionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.p = fixture()
        validate(self.p)
        self.j = Journal(self.root)
        self.addCleanup(self.j.owner.close)
        self.r = Fake(self.p)
        self.s = Session(self.r, None, self.j, self.p)
        self.permit = dict(op="permit", session=self.s.sid, revision=1)

    def reserve(self):
        ticket = self.s.command(self.permit)
        self.assertTrue(self.j.latch.exists())
        return dict(op="start", session=self.s.sid, permit=ticket["transmit_permit_id"])

    def start(self):
        key = self.reserve()
        self.s.command(key)
        self.assertTrue(self.r.tx)
        return key

    def test_limits(self):
        for k, v in (
            ("max_watts", 26),
            ("swr_hundredths", 301),
            ("load_watts", 24),
            ("meter_watts", 24),
            ("usb_gain", True),
            ("approval", ""),
            ("release_ms", 0),
            ("max_forward_code", 255),
            ("frame_id", "../x"),
        ):
            with self.subTest(k=k), self.assertRaises(ValueError):
                validate(dict(self.p, **{k: v}))

    def test_stage_requires_same_reviewed_bench_setup(self):
        self.start()
        self.s.deadline = time.monotonic() + 0.05
        self.s.tick()
        nxt = dict(self.p, purpose="dummy-frame", rehearsal=self.s.sid)
        validate(nxt)
        with self.assertRaises(FileNotFoundError):
            self.j.check_prior(nxt)
        from supervisor import local_review

        self.s.finish()
        answers = ["REVIEW " + self.s.sid, "ACCEPT", "0", "0", "0"]
        with patch("builtins.input", side_effect=answers):
            local_review(self.j, self.r, self.p["device_sha256"])
        self.j.check_prior(nxt)
        with self.assertRaises(ValueError):
            self.j.check_prior(dict(nxt, power_code=25))
        with self.assertRaises(ValueError):
            self.j.check_prior(dict(nxt, purpose="field-frame"))

    def test_repeat_release_failure_disqualifies_earlier_success(self):
        self.start()
        self.s.deadline = time.monotonic() + 0.05
        self.s.tick()
        self.assertTrue(self.s.released)
        self.assertFalse(self.j.completed(self.s.sid))
        self.r.stuck = True
        self.s.command({"op": "stop"})
        self.s.finish()
        self.assertFalse(self.j.completed(self.s.sid))
        self.assertTrue(self.j.latch.exists())

    def test_pending_stop_preempts_key(self):
        key = self.reserve()
        self.s.cancel_pending = lambda: True
        with self.assertRaises(ValueError):
            self.s.command(key)
        self.assertFalse(self.r.writes)

    def test_release_three_rx_and_spent_even_after_recovery(self):
        key = self.start()
        before = self.r.reads
        self.s.deadline = time.monotonic() + 0.05
        self.s.tick()
        self.assertTrue(self.s.released)
        self.assertEqual(self.r.reads - before, 3)
        self.assertFalse(self.s.status()["rf_verified"])
        with self.assertRaises(ValueError):
            self.s.command(key)
        with self.assertRaises(FileExistsError):
            self.j.consume("restart", self.p)
        self.j.recover(self.s.sid, {"review": True})
        self.assertFalse(self.j.latch.exists())
        self.assertTrue((self.root / ("spent-" + self.p["frame_id"])).exists())
        self.assertEqual(self.r.writes, [True, False])

    def test_arm_binding_and_expiry(self):
        key = self.reserve()
        for bad in [dict(key, session="other"), dict(key, permit="bad")]:
            with self.assertRaises(ValueError):
                self.s.command(bad)
        self.s.permit_end = 0
        with self.assertRaises(ValueError):
            self.s.command(key)
        self.assertFalse(self.r.writes)

    def test_changed_configuration_denies_key(self):
        key = self.reserve()
        self.r.fields["vox"] = "01"
        with self.assertRaises(ValueError):
            self.s.command(key)
        self.assertFalse(self.r.writes)

    def test_changed_split_blocks_permit(self):
        self.r.fields["split"] = "01"
        with self.assertRaises(ValueError):
            self.s.command(self.permit)

    def test_pause_beyond_deadline_is_a_fault_even_if_rx_returns(self):
        self.start()
        self.s.deadline = 0
        self.s.tick()
        self.assertEqual(self.s.fault, "hard deadline")
        self.assertTrue(self.s.released)

    def test_uncertain_release_then_local_recovery(self):
        from supervisor import local_review

        self.start()
        with patch.object(self.r, "asserted", side_effect=[False, TimeoutError("lost RX")]):
            result = self.s.stop()
        self.assertFalse(result["release_confirmed"])
        self.assertTrue(self.j.latch.exists())
        self.j.owner.close()
        restarted = Journal(self.root)
        self.addCleanup(restarted.owner.close)
        with patch("builtins.input", return_value="no"), self.assertRaises(ValueError):
            local_review(restarted, self.r, self.p["device_sha256"])
        self.assertTrue(restarted.latch.exists())
        with patch("builtins.input", return_value="REVIEW " + self.s.sid):
            local_review(restarted, self.r, self.p["device_sha256"])
        self.assertFalse(restarted.latch.exists())
        self.assertFalse(json.loads((self.root / ("review-" + self.s.sid)).read_text())["accepted"])
        self.assertEqual(self.r.writes.count(True), 1)

    def test_audio_conflict_before_key(self):
        self.s.audio = Player()
        key = self.reserve()
        with patch.object(self.s.audio, "poll", return_value=1), self.assertRaises(ValueError):
            self.s.command(key)
        self.assertFalse(self.r.writes)

    def test_late_receive_evidence(self):
        self.start()
        self.s.p["release_ms"] = 100
        with patch.object(self.r, "asserted", side_effect=lambda: time.sleep(0.03)):
            self.s.stop()
        self.assertFalse(self.s.released)
        self.assertIn("late RX", self.s.fault)

    def test_heartbeat_does_not_extend_deadline(self):
        self.start()
        end = self.s.deadline
        packet = dict(op="heartbeat", session=self.s.sid, nonce=self.s.nonce)
        self.s.command(packet)
        self.assertEqual(end, self.s.deadline)
        with self.assertRaises(ValueError):
            self.s.command(packet)
        self.s.pulse_end = 0
        self.s.tick()
        self.assertEqual(self.r.writes, [True, False])
        self.assertEqual(self.s.fault, "heartbeat lost")

    def test_lost_ack_disconnect_and_meter_trips(self):
        for mode in (
            "lost_ack",
            "disconnect",
            "forward",
            "swr",
            "changed",
            "silent_power",
        ):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as d:
                j = Journal(Path(d))
                self.addCleanup(j.owner.close)
                radio = Fake(self.p)
                s = Session(radio, None, j, self.p)
                radio.lost_ack = mode == "lost_ack"
                if mode in ("forward", "swr"):
                    radio.fields[mode] = "0099"
                    s.checks = iter([mode])
                if mode == "silent_power":
                    radio.fields["forward"] = "0001"
                    s.checks = iter(["forward"])
                with contextlib.ExitStack() as stack:
                    a, b = socket.socketpair()
                    stack.enter_context(a)
                    stack.enter_context(b)
                    ticket = s.command(dict(op="permit", session=s.sid, revision=1))
                    b.sendall(
                        json.dumps(
                            dict(op="start", session=s.sid, permit=ticket["transmit_permit_id"])
                        ).encode()
                        + b"\n"
                    )

                    def disconnect():
                        try:
                            if select.select([b], [], [], 0.3)[0]:
                                b.recv(2048)
                        finally:
                            b.shutdown(socket.SHUT_WR)

                    peer = threading.Thread(target=disconnect)
                    peer.start()
                    if mode == "changed":
                        s.checks = iter(["mode"])
                        s.config["mode"] = "other"
                    if mode in ("forward", "swr", "changed", "silent_power"):
                        with self.assertRaises(ValueError):
                            serve(a, s)
                    else:
                        serve(a, s)
                    peer.join(1)
                self.assertEqual(radio.writes, [True, False])
                self.assertTrue(s.released)
                self.assertEqual(s.phase, "faulted")

    def test_silent_keyed_radio_is_not_release(self):
        self.start()
        self.r.stuck = True
        result = self.s.command({"op": "stop"})
        self.assertFalse(result["release_confirmed"])
        self.assertIsNone(result["observed_ptt_asserted"])
        self.assertEqual(self.s.phase, "faulted")
        self.assertTrue(self.j.latch.exists())

    def test_meter_samples_preserve_peak_and_time(self):
        self.assertIsNone(self.s.status()["meters"]["alc"])
        self.start()
        self.s.checks = iter(["alc"] * 4)
        for i, value in enumerate(("0000", "0120", "0003", "0255"), 1):
            self.r.fields["alc"] = value
            self.s.poll_at = 0
            self.s.tick()
            reading = self.s.status()["meters"]["alc"]
            self.assertEqual(reading["latest"], int(value))
            self.assertEqual(reading["samples"], i)
            self.assertGreaterEqual(reading["elapsed_ms"], 0)
            if i == 3:
                self.assertEqual(reading["peak"], 120)
        self.s.stop()
        saved = json.loads((self.root / ("result-" + self.s.sid)).read_text())
        self.assertEqual(saved["status"]["meters"]["alc"]["peak"], 255)
        self.assertIsNone(saved["status"]["meters"]["swr"])

    def test_invalid_alc_is_never_zero(self):
        self.start()
        self.s.checks = iter(["alc"] * 3)
        for bad in ("000a", "0256", "00"):
            self.r.fields["alc"] = bad
            self.s.poll_at = 0
            with self.assertRaisesRegex(ValueError, "invalid meter BCD"):
                self.s.tick()
        self.assertIsNone(self.s.status()["meters"]["alc"])
        self.s.stop("invalid meter")

    def test_player_normal(self):
        self.s.silent = False
        self.s.audio = Player()
        self.start()
        self.s.play_at = 0
        self.s.tick()
        self.assertTrue(self.s.audio.playing)
        self.s.audio.finished = True
        self.s.tick()
        self.assertTrue(self.s.audio_complete and self.s.released)

    def test_player_stall(self):
        self.s.silent = False
        self.s.audio = Player()
        self.start()
        self.s.deadline = time.monotonic() + 0.05
        self.s.tick()
        self.assertTrue(self.s.audio.stopped)
        self.assertEqual(self.s.phase, "faulted")
        self.assertFalse(self.s.audio_complete)

    def test_no_assert_on_journal_failure(self):
        with patch.object(self.j, "save", side_effect=OSError), self.assertRaises(OSError):
            self.reserve()
        self.assertFalse(self.r.writes)

    def test_release_before_audit_failure(self):
        self.start()
        with patch.object(self.j, "save", side_effect=OSError):
            self.s.command({"op": "stop"})
        self.assertTrue(self.s.released)
        self.assertEqual(self.s.phase, "faulted")
        self.assertFalse(self.r.tx)

    def test_transport_with_pseudoterminal(self):
        # Only the virtual master can receive these test writes.
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        tty.setraw(slave)
        radio = Radio(slave)

        def peer():
            for expected_cmd, value in (
                ("1c0001", "fb"),
                ("1c00", "1c0001"),
                ("1c0000", "fb"),
                ("1c00", "1c0000"),
                ("1c00", "1c0002"),
                ("1c00", "1c0100"),
            ):
                if not select.select([master], [], [], 1)[0]:
                    return
                req = os.read(master, 128)
                if req != bytes.fromhex("fefe76e0" + expected_cmd + "fd"):
                    return
                os.write(master, req + bytes.fromhex("fefee076" + value + "fd"))

        thread = threading.Thread(target=peer)
        thread.start()
        radio.drive(True)
        self.assertTrue(radio.asserted())
        radio.drive(False)
        self.assertFalse(radio.asserted())
        for error in (ValueError, ValueError, TimeoutError):
            with self.assertRaises(error):
                radio.asserted()
        thread.join(1)


@unittest.skipUnless(os.getenv("ATTENDED_TEST_BINARY"), "set ATTENDED_TEST_BINARY for Rust MCP")
class McpTests(unittest.TestCase):
    def setUp(self):
        from client import Client

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        reception_gains = {
            "test_twenty_percent_mcp": 200,
            "test_forty_percent_mcp": 400,
            "test_eighty_percent_mcp": 800,
        }
        if self._testMethodName.startswith(("test_rf25_20m_", "test_rf25_40m_")):
            from test_phone import reduced_quarter
            from phone_run import start_on_hold

            dial = 7096500 if self._testMethodName.startswith("test_rf25_40m_") else 14113500
            with patch("phone_run.live_capture"):
                self.p = start_on_hold(dict(reduced_quarter(), dial_hz=dial), root)
        elif self._testMethodName.startswith("test_rf40_"):
            from test_phone import nominal_forty
            from phone_run import start_on_hold

            profile = nominal_forty()
            if self._testMethodName.startswith("test_rf40_20m_"):
                profile["dial_hz"] = 14105000 if self._testMethodName.endswith("_original") else 14113500
            if self._testMethodName.startswith("test_rf40_20m_reduced"):
                profile["gain_permille"] = 600
            if self._testMethodName != "test_rf40_forward_trip":
                profile["max_forward_code"] = 95
            with patch("phone_run.live_capture"):
                self.p = start_on_hold(profile, root)
        elif self._testMethodName in reception_gains:
            from test_phone import manual_profile
            from phone_run import start_on_hold

            gain = reception_gains[self._testMethodName]
            p = dict(manual_profile(), dial_hz=7096500, gain_permille=gain, usb_gain=239)
            with patch("phone_run.live_capture"):
                self.p = start_on_hold(p, root)
        elif self._testMethodName == "test_unscored_player_and_mcp":
            from test_phone import reception_profile

            self.p = dict(
                reception_profile(),
                dial_hz=7096500,
                nominal_percent=25,
                power_code=63,
                gain_permille=50,
            )
        elif self._testMethodName in ("test_silent_alc_mcp", "test_muted_alc_mcp"):
            from test_silent_alc import probe
            from phone_run import start_on_hold

            self.p = start_on_hold(probe(), root)
            if self._testMethodName == "test_muted_alc_mcp":
                self.p["purpose"] = "dummy-alc-muted"
        elif self._testMethodName in ("test_zero_pair_mcp", "test_five_pair_mcp"):
            from test_matched import control, signal
            from phone_run import start_on_hold

            p = control() if self._testMethodName == "test_zero_pair_mcp" else signal("a"*32)
            self.p = start_on_hold(p, root)
        elif self._testMethodName in ("test_sweep_mcp", "test_one_count_mcp"):
            from test_sweep import one_count, sweep
            from phone_run import start_on_hold

            self.p = start_on_hold(one_count() if self._testMethodName == "test_one_count_mcp" else sweep(), root)
        else:
            self.p = fixture()
        self.radio = Fake(self.p)
        j = Journal(root)
        self.addCleanup(j.owner.close)
        self.s = Session(self.radio, None, j, self.p)
        listener = socket.socket(socket.AF_UNIX)
        self.addCleanup(listener.close)
        endpoint = str(root / "test.sock")
        listener.bind(endpoint)
        listener.listen(1)
        listener.settimeout(3)
        self.c = Client(os.environ["ATTENDED_TEST_BINARY"], endpoint, root / "audit")
        self.conn, _ = listener.accept()
        self.addCleanup(self.conn.close)
        # Phone-held faults are reported to the MCP monitor after release.
        operator = Mock(spec=["check"]) if self.p.get("power_basis") == "setting-only" else None
        self.thread = threading.Thread(
            target=serve, args=(self.conn, self.s), kwargs={"operator": operator}, daemon=True
        )
        self.thread.start()
        self.addCleanup(self.join_server)
        self.addCleanup(self.c.close)
        self.c.initialize()

    def join_server(self):
        self.thread.join(2)
        self.assertFalse(self.thread.is_alive())

    def start(self):
        return self.c.start(
            self.p["frame_id"], self.p["purpose"], self.p["sha256"], self.p.get("dial_hz")
        )

    def test_muted_alc_mcp(self):
        self.silent_alc_run(0)
        samples = [e for e in self.s.events if e["event"] == "mixer"]
        self.assertGreaterEqual(len(samples), 2)
        self.assertTrue(all(s["left_muted"] and s["right_muted"] for s in samples))

    def test_silent_alc_mcp(self):
        self.silent_alc_run(1)

    def silent_alc_run(self, enabled):
        self.s.mixer_check = lambda observe: observe(enabled, (118, 118))
        self.s.attach_audio(Player())
        state = self.start()
        self.radio.fields["alc"] = "0009"
        status = self.c.monitor(state)
        self.assertEqual(status["phase"], "closed")
        self.assertTrue(status["ptt_released"])
        self.assertFalse(self.s.audio.playing)
        self.assertFalse(status["audio_complete"])
        self.assertGreaterEqual(status["meters"]["alc"]["samples"], 2)
        self.assertEqual(self.radio.writes, [True, False])
        self.assertFalse(any(e["event"] == "play" for e in self.s.events))

    def test_zero_pair_mcp(self):
        self.matched_mcp(False)

    def test_five_pair_mcp(self):
        self.matched_mcp(True)

    def matched_mcp(self, trip):
        self.s.mixer_check = lambda observe: observe(1, (118, 118))
        player = Player()

        def accepted():
            if not getattr(player, "progress", 0):
                player.first_ns = player.progress_ns = time.monotonic_ns()
                player.progress = 40000
                if trip:
                    self.radio.fields["alc"] = "0001"
            return False

        player.complete = accepted
        self.s.attach_audio(player)
        status = self.c.monitor(self.start())
        self.assertEqual(status["fault"], "sweep endpoint alc" if trip else None)
        self.assertEqual(status["phase"], "faulted" if trip else "closed")
        self.assertTrue(status["ptt_released"] and player.stopped)
        self.assertFalse(status["audio_complete"])
        self.assertEqual(self.radio.writes, [True, False])
        self.assertEqual(sum(e["event"] == "matched_window" for e in self.s.events), int(not trip))
        self.assertEqual(sum(e["event"] == "rx" for e in self.s.events), 3)

    def test_one_count_mcp(self):
        self.s.mixer_check = lambda observe: observe(1, (118, 118))
        player = Player()

        def accepted():
            if not getattr(player, "progress", 0):
                player.first_ns = player.progress_ns = time.monotonic_ns()
                player.progress = 512
                self.radio.fields["alc"] = "0001"
            return False

        player.complete = accepted
        self.s.attach_audio(player)
        status = self.c.monitor(self.start())
        self.assertEqual(status["fault"], "sweep endpoint alc")
        self.assertTrue(status["ptt_released"] and player.stopped)
        self.assertEqual(self.radio.writes, [True, False])
        self.assertEqual(status["meters"]["alc"]["peak"], 1)
        self.assertEqual(sum(e["event"] == "alc_one_used" for e in self.s.events), 1)
        self.assertEqual(sum(e.get("field") == "alc" and e.get("raw") == "0001"
                             for e in self.s.events), 2)

    def test_sweep_mcp(self):
        self.s.mixer_check = lambda observe: observe(1, (118, 118))
        self.s.audio = Player()
        self.s.play_at = 0
        self.assertIsNone(self.c.call("link_get_ptt_session")["attended"]["meters"]["alc"])
        state = self.start()
        self.radio.fields["alc"] = "0003"
        status = self.c.monitor(state)
        self.assertEqual(status["meters"]["alc"]["peak"], 3)
        self.assertEqual(status["fault"], "sweep endpoint alc")
        tx = self.c.call("radio_get_tx_telemetry")["fields"]
        self.assertEqual(tx["alc"]["value"], "0003")
        self.assertIsNone(tx["rf_onset"]["value"])
        self.assertEqual(self.c.call("radio_get_audio_telemetry")["fields"]["left_db"]["value"], -10)
        self.assertIsNone(self.c.call("radio_get_rx_telemetry")["fields"]["level:RF"]["value"])
        self.assertTrue(status["ptt_released"])
        self.assertFalse(status["audio_complete"])
        self.assertEqual(self.radio.writes, [True, False])

    def test_mcp_roundtrip(self):
        self.radio.fields["alc"] = "0017"
        status = self.c.monitor(self.start())
        for field in ("forward", "swr", "alc"):
            self.assertGreater(status["meters"][field]["samples"], 0)
        self.assertEqual(status["meters"]["alc"]["peak"], 17)
        self.assertEqual(status["meters"], self.c.call("link_get_ptt_session")["attended"]["meters"])
        self.assertEqual(status["phase"], "closed")
        self.assertTrue(status["ptt_released"])
        self.assertFalse(status["rf_verified"])
        with self.assertRaises(ValueError):
            self.start()
        self.assertEqual(self.radio.writes, [True, False])

    def test_mcp_stop_without_permit(self):
        self.start()
        status = self.c.call("radio_ptt_request", action="key_down")
        self.assertTrue(status["release_confirmed"])
        self.assertFalse(self.radio.tx)

    def test_mcp_death(self):
        self.start()
        self.c.proc.kill()
        self.thread.join(1)
        self.assertEqual(self.radio.writes, [True, False])
        self.assertEqual(self.s.phase, "faulted")

    def test_mcp_heartbeat_loss(self):
        self.s.limit = 1
        self.start()
        time.sleep(0.7)
        self.assertFalse(self.radio.tx)
        self.assertEqual(self.s.fault, "heartbeat lost")

    def test_rf40_detached_mcp(self):
        self.fragment_mcp("detached", 0)

    def test_rf40_full_repair_mcp(self):
        self.fragment_mcp("full", 122)

    def fragment_mcp(self, mode, index, record=b"\x00\x0aTEST FRAME" + bytes(3309)):
        import station
        from fragments import digest
        from fragment_transfer import stage
        from test_phone import nominal_forty
        from phone_run import start_on_hold

        binary = Path(os.environ["ATTENDED_TEST_BINARY"]).resolve()
        template = dict(nominal_forty(), max_forward_code=95)
        profile, data = stage(template, record, digest(record), mode, index, binary)
        root = self.s.journal.root
        path = root / "record"
        path.write_bytes(record)
        with patch("phone_run.live_capture"):
            self.p.update(start_on_hold(profile, root))
        self.assertEqual(self.s.p, self.p)
        with patch.object(station, "RECORD", path), patch.object(station, "trusted") as trust:
            samples = station.waveform(self.p, data, binary)
            trust.assert_called_once_with(path)
            with self.assertRaisesRegex(ValueError, "fragment waveform"):
                station.waveform(dict(self.p, fragment_index=(0 if index else 1)), data, binary)
        self.radio.fields["tuner"] = "01"
        self.s.mixer_check = lambda observe: observe(1, (108, 108))
        self.virtual_player(samples)
        self.assertEqual(sum(e["event"] == "rx" for e in self.s.events), 3)

    def test_rf40_audio80_mcp(self):
        self.assertEqual(self.radio.fields["power"], "0102")
        # Reproduce the saved prefix, then hold at the inclusive limit.
        # The samples after 84 are synthetic.
        read = self.radio.read
        forward = iter(("0001", "0079", "0080", "0083", "0084"))

        def sample(field):
            if self.radio.tx and field == "forward":
                return next(forward, "0095")
            return read(field)

        with patch.object(self.radio, "read", sample):
            self.baseline_mcp(800)
        self.assertEqual(self.s.meters["forward"]["peak"], 95)

    def test_rf40_20m_comparison(self):
        self.assertEqual(self.radio.fields["frequency"], "0035111400")
        self.baseline_mcp(800)

    def test_rf40_20m_original(self):
        self.assertEqual(self.radio.fields["frequency"], "0050101400")
        self.baseline_mcp(800)

    def test_rf25_40m_reduced(self):
        self.assertEqual(self.radio.fields["frequency"], "0065090700")
        self.assertEqual(self.radio.fields["power"], "0063")
        self.baseline_mcp(600)

    def test_rf25_40m_forward(self):
        self.forward_trip("0096")

    def test_rf25_40m_swr(self):
        self.meter_trip("swr", "0081", "swr trip")

    def test_rf25_40m_alc(self):
        self.meter_trip("alc", "0120", "reception ALC trip")

    def test_rf25_20m_reduced(self):
        self.assertEqual(self.radio.fields["frequency"], "0035111400")
        self.assertEqual(self.radio.fields["power"], "0063")
        self.baseline_mcp(600)

    def test_rf25_20m_forward(self):
        self.forward_trip("0096")

    def test_rf25_20m_swr(self):
        self.meter_trip("swr", "0081", "swr trip")

    def test_rf25_20m_alc(self):
        self.meter_trip("alc", "0120", "reception ALC trip")

    def test_rf40_20m_reduced(self):
        self.assertEqual(self.radio.fields["frequency"], "0035111400")
        self.assertEqual(self.radio.fields["power"], "0102")
        self.baseline_mcp(600)

    def test_rf40_20m_reduced_trip(self):
        self.assertEqual(self.p["gain_permille"], 600)
        self.forward_trip("0096")

    def test_rf40_20m_reduced_swr(self):
        self.meter_trip("swr", "0081", "swr trip")

    def test_rf40_20m_reduced_alc(self):
        self.meter_trip("alc", "0120", "reception ALC trip")

    def test_rf40_20m_trip(self):
        self.forward_trip("0096")

    def test_rf40_forward_trip(self):
        self.forward_trip("0084")

    def test_rf40_higher_forward_trip(self):
        self.forward_trip("0096")

    def forward_trip(self, raw):
        self.meter_trip("forward", raw, "forward trip")

    def meter_trip(self, field, raw, fault):
        self.radio.fields["tuner"] = "01"
        self.s.mixer_check = lambda observe: observe(1, (108, 108))
        self.s.attach_audio(Player())
        state = self.start()
        self.radio.fields[field] = raw
        status = self.c.monitor(state)
        self.assertEqual(status["fault"], fault)
        self.assertTrue(status["ptt_released"])
        self.assertFalse(status["audio_complete"])
        self.assertEqual(self.radio.writes, [True, False])
        self.assertEqual(sum(e["event"] == "rx" for e in self.s.events), 3)

    def test_eighty_percent_mcp(self):
        self.baseline_mcp(800)

    def test_forty_percent_mcp(self):
        self.baseline_mcp(400)

    def test_twenty_percent_mcp(self):
        self.baseline_mcp(200)

    def baseline_mcp(self, gain):
        self.assertEqual(self.p["gain_permille"], gain)
        self.radio.fields["tuner"] = "01"
        self.s.mixer_check = lambda observe: observe(1, (108, 108))
        self.full_player("reception-check")
        checks = [e for e in self.s.events if e["event"] == "mixer_checked"]
        self.assertEqual([(e["mixer_db"], e["gain_permille"]) for e in checks], [(-20, gain)])
        self.assertGreater(sum(e["event"] == "mixer" for e in self.s.events), 1)
        self.assertEqual(sum(e["event"] == "rx" for e in self.s.events), 3)

    def test_unscored_player_and_mcp(self):
        self.radio.fields["tuner"] = "01"
        self.s.journal.check_prior(self.p)
        self.full_player("reception-check")
        self.assertFalse(self.s.status()["rf_verified"])
        self.assertEqual(sum(e["event"] == "rx" for e in self.s.events), 3)

    def test_full_player_and_mcp(self):
        self.full_player("dummy-frame")

    def full_player(self, purpose):
        import hashlib
        import station
        import wave

        # Generate and verify a full native frame offline. No device code is linked.
        token = self.p["frame_id"]
        binary = Path(os.environ["ATTENDED_TEST_BINARY"]).resolve()
        raw = subprocess.run(
            [str(binary), "encode-frame", "1", "153", "-", "-", "pcm-f32le"],
            input=token.encode(),
            capture_output=True,
            check=True,
            timeout=30,
            env={},
        ).stdout
        import array

        pcm = array.array("h", (round(x * 32767) for x in array.array("f", raw)))
        root = self.s.journal.root
        with wave.open(str(root / "test.wav"), "wb") as w:
            w.setparams((1, 2, 48000, 0, "NONE", ""))
            w.writeframes(pcm.tobytes())
        data = (root / "test.wav").read_bytes()
        self.p.update(sha256=hashlib.sha256(data).hexdigest(), purpose=purpose)
        samples = station.waveform(self.p, data, binary)
        self.assertEqual(len(samples), 516096)
        with self.assertRaises(ValueError):
            station.waveform(self.p, data + b"x", binary)
        self.virtual_player(samples)

    def virtual_player(self, samples):
        import station

        root = self.s.journal.root
        here = Path(__file__).resolve().parent
        player = root / "virtual"
        subprocess.run(
            [
                "cc",
                "-O2",
                "-Wall",
                "-Wextra",
                "-Werror",
                str(here / "player.c"),
                str(here / "virtual_pcm.c"),
                "-o",
                str(player),
            ],
            check=True,
        )
        with patch.object(station, "PLAYER", player), patch.object(station, "trusted"):
            self.s.attach_audio(station.Audio(samples))
        self.addCleanup(self.s.audio.abort)
        self.s.silent = False
        self.s.limit = 6.2
        state = self.start()
        self.radio.fields["alc"] = "0017"
        status = self.c.monitor(state)
        for field in ("forward", "swr", "alc"):
            self.assertGreater(status["meters"][field]["samples"], 0)
        self.assertEqual(status["meters"]["alc"]["peak"], 17)
        self.assertEqual(status["meters"], self.c.call("link_get_ptt_session")["attended"]["meters"])
        self.assertEqual(status["phase"], "closed")
        self.assertTrue(status["audio_complete"])
        fields = self.c.call("radio_get_audio_telemetry")["fields"]
        self.assertEqual(fields["submitted_frames"]["value"], 258048)
        self.assertEqual(fields["underruns"]["value"], 0)
        self.assertGreaterEqual(fields["alsa_first"]["value"], fields["play"]["value"])
        self.assertLess(fields["rms_dbfs"]["value"], fields["peak_dbfs"]["value"])
        self.assertTrue(status["ptt_released"])
        self.assertEqual(self.radio.writes, [True, False])
        self.c.close()
        self.join_server()
        self.assertTrue(self.s.journal.completed(self.s.sid))
