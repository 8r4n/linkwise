"""Synthetic brackets exercise the field path without a network or RF."""
from datetime import datetime, timedelta
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import wave

import bracket
from listen import bounds, eligible, listen
from sounder import UTC, load_json, save, verify_timing

ONSET = datetime(2026, 1, 1, 20, 11, 30)
T = bracket.epoch_seconds(ONSET)
SLOT = dict(token="HTEST0123", utc=ONSET.strftime(UTC), center_hz=7100000,
            band="40m", receivers=["R01"])
PLAN = dict(kind="field", slots=[SLOT])
CONFIG = dict(host="kiwisdr.kk6uc.org", receiver="R01", authorized=True,
              agreement_id="offline fixture", port=443, gain_db=50, wwv_browser=True,
              centers_hz=[10000000, 7100000], max_visits=1, residual_bound_ms=90,
              from_utc="2026-01-01T20:09:10Z", until_utc="2026-01-01T20:13:25Z")


def fixture(delay=0, slip=0):
    pre, post = bracket.windows(T)
    first = pre * 1000 - 5120 + 150
    packets = []
    levels = []
    for i in range(4640):
        elapsed = (i + 1) * 512 / 12
        phase = ("before" if i < 420 else "transition" if i < 1058 else
                 "target" if i < 3917 else "transition" if i < 4060 else "after")
        arrival = elapsed + (delay if phase == "after" else 0)
        packets.append([arrival, first + arrival, (i - 4) % 2**32,
                        132 if i in (420, 3917) else 128, 1034, 12000, phase,
                        7098500 if 420 <= i < 3917 else 10000000, 0, True, i])
    for phase, minute in [("before", pre), ("after", post)]:
        group = [p for p in packets if p[6] == phase]
        k = round((minute * 1000 - first + 150 - group[0][-1] * 512 / 12) / 5)
        if phase == "after":
            k += slip
        for i in range(len(group) * 512 // 60):
            tone = 0 <= i - k < 160 or (i > k and (i - k) % 200 == 0)
            levels.append([phase, 40 if tone else 5, 5, 10])
    clocks = [dict(peer=bracket.PEER, stratum=1, offset_ms=1, delay_ms=4,
                   utc_ms=first + t, monotonic_ms=t) for t in (-10, packets[-1][0] + 5)]
    return dict(onset=T, center_hz=7100000, clocks=clocks, packets=packets, levels=levels)


class Calibration(unittest.TestCase):
    def test_starlink_reply(self):
        for fault in ("valid", "wrong-source", "stratum", "leap", "mismatch", "late"):
            with self.subTest(fault=fault), patch("bracket.socket.socket") as sock, \
                    patch("bracket.subprocess.check_output") as status, \
                    patch("bracket.time.time_ns", return_value=T * 10**9), \
                    patch("bracket.time.time", return_value=T + (.1 if fault == "late" else .004)):
                status.side_effect = ["yes", "other" if fault == "wrong-source" else bracket.PEER]
                connection = sock.return_value.__enter__.return_value

                def answer(size):
                    packet = bytearray(48)
                    packet[0] = 0xe4 if fault == "leap" else 0x24
                    packet[1] = 2 if fault == "stratum" else 1
                    if fault != "mismatch":
                        packet[24:32] = connection.send.call_args[0][0][40:48]
                    reference = ((T + 2208988800) << 32) + round(.003 * 2**32)
                    struct.pack_into("!QQ", packet, 32, reference, reference)
                    return packet

                connection.recv.side_effect = answer
                if fault == "valid":
                    clock = bracket.clock_sample()
                    self.assertAlmostEqual(clock["offset_ms"], 1, places=2)
                    self.assertAlmostEqual(clock["delay_ms"], 4, places=2)
                    connection.connect.assert_called_once_with((bracket.PEER, 123))
                else:
                    with self.assertRaises(ValueError):
                        bracket.clock_sample()

    def test_interpolation_and_starlink(self):
        fit = bracket.calibrate(fixture(20))
        self.assertAlmostEqual(fit["before"]["delay_ms"], 151, places=1)
        self.assertAlmostEqual(fit["effective_delay_ms"], 161, delta=2)
        self.assertFalse(fit["absolute_timing_verified"])
        self.assertEqual(fit["start_utc"][:19], "2026-01-01T20:10:40")
        self.assertEqual(fit["after"]["ticks"], 9)
        with self.assertRaisesRegex(ValueError, "budget"):
            bracket.field_result(fixture(), T, 7100000, 249)

    def test_fail_closed(self):
        for key, col, value in [("clocks", "peer", "unknown"), ("clocks", "delay_ms", 42),
                                ("clocks", "offset_ms", -11), ("clocks", "monotonic_ms", 90),
                                ("packets", 2, 20), ("packets", 3, 2), ("packets", 4, 1000),
                                ("packets", 5, 24000), ("packets", 7, 10000000),
                                ("packets", 8, 1), ("packets", 9, False), ("packets", 1, 0)]:
            evidence = fixture()
            evidence[key][1 if key == "clocks" else 3100][col] = value
            with self.subTest(key=key, col=col), self.assertRaises(ValueError):
                bracket.calibrate(evidence)
        for evidence in (fixture(delay=75), fixture(delay=-35, slip=14)):
            with self.assertRaisesRegex(ValueError, "disagree"):
                bracket.calibrate(evidence)

    def test_retune_and_clock_faults(self):
        for packet, value, reason in [(420, 128, "retune"), (421, 132, "retune"),
                                      (3917, 128, "retune")]:
            trace = fixture()
            trace["packets"][packet][3] = value
            with self.assertRaisesRegex(ValueError, reason):
                bracket.calibrate(trace)
        trace = fixture()
        trace["packets"][2500][1] += 28
        with self.assertRaisesRegex(ValueError, "browser clock step"):
            bracket.calibrate(trace)

    def test_reject_wrong_or_absent_markers(self):
        for fault in ("wwvh", "silent", "no ticks", "incomplete"):
            trace = fixture()
            for i, row in enumerate(trace["levels"]):
                if row[0] == "after":
                    if fault == "wwvh":
                        row[1], row[2] = row[2], row[1]
                    if fault == "silent" or (fault == "no ticks" and i > 6400):
                        row[1] = 5
            if fault == "incomplete":
                trace["levels"].pop()
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                bracket.calibrate(trace)

    @unittest.skipUnless(os.getenv("LINKWISE_TEST_BINARY"), "set LINKWISE_TEST_BINARY")
    def test_modem_with_calibrated_start(self):
        self._check_modem(ONSET, SLOT, PLAN, CONFIG, fixture())

    @unittest.skipUnless(os.getenv("LINKWISE_TEST_BINARY"), "set LINKWISE_TEST_BINARY")
    def test_modem_with_wwvb_time(self):
        import test_wwvb_time as lf
        self._check_modem(lf.EPOCH, lf.SLOT, lf.PLAN, lf.CONFIG, lf.fixture())

    def _check_modem(self, onset, slot, plan, config, trace):
        import numpy as np
        from scipy.signal import resample_poly
        from analysis import RATE, digest, pcm, read_audio
        from sounder import prepare, run

        binary = Path(os.environ["LINKWISE_TEST_BINARY"])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            save(root / "plan.json", plan)
            token = prepare(root, binary, slot["token"])
            ref = (root / "references" / token / "reference.wav").read_bytes()
            x = read_audio(ref)[1]
            y = np.random.RandomState(40).randn(bracket.BLOCKS * 512) * .002
            samples = resample_poly(x, 1, 4)
            y[600000:600000 + len(samples)] += samples
            raw = np.rint(y * 32767).astype("<i2").tobytes()
            with patch("bracket.acquire", return_value=(trace, raw)):
                listen(root, config, clock=lambda: bounds(slot, config)[0])
            visit = root / "visits" / token
            monitor = pcm(x * .8)
            (visit / "monitor.wav").write_bytes(monitor)
            save(visit / "proof.json", dict(kind="field", token=token, confirmed=True,
                 reference_sha256=digest(ref), center_hz=7100000, start_utc=slot["utc"],
                 end_utc=(onset + timedelta(seconds=len(x)/RATE)).isoformat() + "Z",
                 power_setting="raw 0000", armed_monitor=True, continuous=True,
                 monitor_sha256=digest(monitor), release_verified=True))
            def score():
                return run(root, binary, clock=lambda: onset + timedelta(hours=1))[0]
            row = score()
            self.assertEqual(row["outcome"], "exact", row)
            self.assertIsNone(row["forward_w"])
            self.assertIsNone(row["reflected_w"])
            self.assertEqual(row["power_setting"], "raw 0000")
            original = load_json(visit / "proof.json")
            for change in (dict(confirmed=False), dict(release_verified=False),
                           dict(armed_monitor=False), dict(continuous=False)):
                save(visit / "proof.json", dict(original, **change))
                self.assertEqual(score()["outcome"], "excluded")
            save(visit / "proof.json", original)
            if config.get("wwvb_browser"):
                self.assertEqual(row["timing"], "WWVB")
                self.assertEqual(row["wwvb_before_utc"], "2026-12-22T18:46:00Z")
                details = load_json(root / "results" / row["details"])
                self.assertEqual(details["input_gain"], 0.5)
            else:
                self.assertAlmostEqual(row["wwv_effective_ms"], 151, delta=2)
            (visit / config["receiver"] / "calibration.json").unlink()
            self.assertEqual(score()["outcome"], "excluded")

    def test_bounds(self):
        self.assertEqual(eligible(PLAN, CONFIG), [SLOT])
        for change in (dict(wwv_browser=False), dict(centers_hz=[7100000]),
                       dict(residual_bound_ms=None), dict(port=8073),
                       dict(from_utc="2026-01-01T20:09:11Z"),
                       dict(until_utc="2026-01-01T20:13:24Z")):
            with self.assertRaises(ValueError):
                eligible(PLAN, dict(CONFIG, **change))
        self.assertEqual(bracket.windows(90), (-60, 180))
        self.assertEqual(bracket.windows(3510), (3420, 3660))

    def test_field_receipt_and_replay(self):
        for delay in (0, 90):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                save(root / "plan.json", PLAN)
                visit = root / "visits" / SLOT["token"] / "R01"
                pcm = b"\x01\x00" * (bracket.BLOCKS * 512)
                with patch("bracket.acquire", return_value=(fixture(delay), pcm)) as acquire:
                    for _ in range(2):
                        listen(root, CONFIG, clock=lambda: bounds(SLOT, CONFIG)[0])
                    acquire.assert_called_once_with(T, SLOT["center_hz"])
                receipt = load_json(root / "listening/R01/HTEST0123.json")
                if delay:
                    self.assertEqual(receipt["state"], "failed")
                    self.assertFalse((visit / "capture.json").exists())
                    self.assertFalse((visit / "audio.wav").exists())
                    continue
                self.assertEqual(receipt["state"], "recorded")
                with wave.open(str(visit / "audio.wav")) as wav:
                    self.assertEqual(wav.readframes(wav.getnframes()), pcm)
                meta = load_json(visit / "capture.json")
                self.assertIn("wwv_slip_ms", verify_timing(visit, receipt, meta, SLOT))
                with self.assertRaisesRegex(ValueError, "mismatch"):
                    verify_timing(visit, receipt, dict(meta, start_utc=SLOT["utc"]), SLOT)
                save(visit / "trace.json", {})
                with self.assertRaisesRegex(ValueError, "changed"):
                    verify_timing(visit, receipt, meta, SLOT)


@unittest.skipUnless(Path("/usr/bin/firefox").exists(), "requires local Firefox")
class BrowserFixture(unittest.TestCase):
    def test_data_path(self):
        self._data_path(False)

    def test_wwvb_data_path(self):
        self._data_path(True)

    def _data_path(self, lf):
        import base64
        from kiwi_browser import browser
        observer = Path(__file__).with_name("bracket.js").read_text()
        with browser() as session:
            session.nav("about:blank")
            prefix = "const wwvbTime=true;" if lf else ""
            result = session.js(prefix + """
                const ws_snd = {readyState: 1, url: 'wss://kiwisdr.kk6uc.org/fixture',
                    addEventListener(name, fn) {this[name] = fn;}};
                const retainPcm = true, audio_input_rate = 12000, manGain = 50,
                      audio_compression = false, agc = 0, ext_get_mode = () => 'usb',
                      ext_get_freq_Hz = () => ({carrier: 10000000}),
                      ext_get_passband = () => ({low:300, high:2600});
            """ + observer + """
                const r = window.lwSession;
                const data = new ArrayBuffer(1034), v = new DataView(data);
                [83,78,68].forEach((c,i) => v.setUint8(i,c));
                v.setInt16(10, -2570, false);
                ws_snd.message({data});
                r.phase='target';
                v.setInt16(10, 1234, false);
                ws_snd.message({data});
                v.setUint8(3,128);
                v.setInt16(10, -1234, true);
                ws_snd.message({data});
                r.phase='after';
                ws_snd.message({data});
                const clean = !r.fault;
                ws_snd.close();
                return [clean,r.fault,r.packets.length,r.levels.length,r.pcm,r.code];
            """)
        self.assertEqual(result[:4], [True, True, 4, 16])
        if lf:
            self.assertEqual(len(result[5]), 8)
            self.assertEqual(result[5][0], ["before", -2570, 0])
            self.assertEqual(result[5][4], ["after", -1234, 0])
        else:
            self.assertEqual(result[5], [])
        self.assertEqual([base64.b64decode(p) for p in result[4]],
                         [v.to_bytes(2, "little", signed=True) + bytes(1022) for v in (1234, -1234)])
