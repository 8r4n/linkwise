"""Hardware-free campaign tests. Set LINKWISE_TEST_BINARY for a full modem replay."""
from datetime import datetime, timedelta
import os
from pathlib import Path
import tempfile
import shutil
import unittest
import wave

import numpy as np

from analysis import Detector, digest, invoke, match, read_audio, estimate, pcm
from demo import fixture
from listen import LEAD, eligible, listen
from priority import rank
from rehearsal import exercise
from sounder import UTC, aggregate, power_observations, load_json, run, save, schedule, prepare

NOW = datetime(2026, 1, 1, 20)
TOKEN = "HTEST0001"


def plan():
    return dict(kind="field", slots=[dict(token=TOKEN, center_hz=7100000,
                band="40m", utc=NOW.strftime(UTC), receivers=["R01"])])


class Bench(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.config = dict(authorized=True, agreement_id="fixture", host="example.invalid",
                           receiver="R01", port=8073, client="/test", python="/test",
                           gain_db=5, from_utc="2026-01-01T19:59:00Z",
                           until_utc="2026-01-01T20:02:00Z", centers_hz=[7100000],
                           max_visits=1)
        save(self.root / "plan.json", plan())

    def test_optional_watts(self):
        self.assertEqual(power_observations({}), dict(forward_w=None, reflected_w=None))
        self.assertEqual(power_observations(dict(forward_w=None, reflected_w=0))["reflected_w"], 0)
        for value in [False, 0, -1, float("inf"), float("nan"), "5"]:
            with self.assertRaises(ValueError):
                power_observations(dict(forward_w=value))
        for value in [True, -1, 3, float("nan")]:
            with self.assertRaises(ValueError):
                power_observations(dict(forward_w=2, reflected_w=value))
        rows = [dict(receiver="R01", band="40m", utc="2026-12-23T20:00:00Z",
                     outcome="exact", **power_observations(dict(power_setting=label)))
                for label in ("raw 0000", "nominal 5 W")]
        groups = list(aggregate(rows))
        self.assertEqual(len(groups), 2)
        self.assertTrue(all(g["valid"] == 1 and g["forward_w"] is None for g in groups))

    def test_virtual_campaign(self):
        report = exercise(self.root / "station.db")
        self.assertEqual(report["counts"]["inhibited_restart"], 18)
        self.assertEqual(report["counts"]["policy_denied"], 216)
        self.assertEqual(report["counts"]["duplicate_denied"], 42)

    def test_no_playback(self):
        with self.assertRaises(ValueError):
            invoke(None, "transmit-frame")

    def test_no_duplicate_ids_or_receivers(self):
        bad = plan()
        bad["slots"] *= 2
        with self.assertRaises(ValueError):
            schedule(bad)
        bad = plan()
        bad["slots"][0]["receivers"] *= 2
        with self.assertRaises(ValueError):
            schedule(bad)

    def test_access_checks_and_expiry(self):
        for change in (dict(authorized=False), dict(max_visits=0), dict(centers_hz=[]),
                       dict(until_utc="2026-01-01T20:00:05Z"), dict(receiver="../")):
            with self.assertRaises(ValueError):
                eligible(plan(), dict(self.config, **change))
        with self.assertRaises(ValueError):
            eligible(dict(plan(), kind="synthetic"), self.config)
        listen(self.root, self.config, clock=lambda: NOW, launch=lambda *_: self.fail())
        self.assertEqual(self.marker()["state"], "missed")

    def marker(self):
        return load_json(self.root / "listening" / "R01" / (TOKEN + ".json"))

    def test_receiver_session_one_claim_and_restart(self):
        calls = []

        def capture(env, timeout):
            self.assertEqual(self.marker()["state"], "claimed")
            self.assertEqual(env["KIWI_RF_KHZ"], "7098.5")
            self.assertEqual(env["KIWI_CAPTURE_S"], "120")
            output = Path(env["KIWI_RUN_DIR"]) / env["KIWI_NODE_ID"] / "original"
            output.mkdir(parents=True)
            with wave.open(str(output / "raw.wav"), "wb") as wav:
                wav.setparams((1, 2, 12000, 0, "NONE", ""))
                wav.writeframes(b"\x01\x00" * 512 * 2813)
            (output.parent / "capture.log").write_text(
                "".join(f"\rBlock: {i:08x}, RSSI:  -95.0 " for i in range(2813)))
            calls.append(timeout)
            return 0

        for _ in range(2):
            listen(self.root, self.config, clock=lambda: NOW - LEAD, launch=capture)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.marker()["state"], "recorded")
        self.assertFalse((self.root / "visits" / TOKEN / "R01" / "capture.json").exists())

    def test_interrupted_does_not_reacquire(self):
        def interrupt(*_):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            listen(self.root, self.config, clock=lambda: NOW - LEAD, launch=interrupt)
        listen(self.root, self.config, clock=lambda: NOW - LEAD, launch=lambda *_: self.fail())
        self.assertEqual(self.marker()["state"], "claimed")

    def test_exact_and_mismatches(self):
        expected = dict(level=1, payload_hex="00", control=153)
        f = dict(expected, samples=dict(start=50, end=70))
        results = match([f, dict(f, level=2), dict(f, control=0), dict(f, payload_hex="01"),
                         dict(f, samples=dict(start=1, end=4))], expected, 10, 80)
        self.assertEqual(results, ["exact", "wrong_level", "wrong_control", "wrong_payload",
                                   "outside_window"])

    def test_dsp(self):
        rng = np.random.RandomState(12)
        x = rng.randn(5000) + 1j * rng.randn(5000)
        detector = Detector(x)
        shifted = x * np.exp(-2j * np.pi * 8 * np.arange(len(x)) / 1000)
        hit = detector.find(np.pad(shifted, (403, 597)), 500)
        self.assertTrue(hit["detected"])
        self.assertEqual((hit["lag_ms"], hit["offset_hz"]), (-97, -8))
        self.assertFalse(detector.find(np.zeros(6000), 500)["detected"])
        self.assertIsNone(estimate(np.zeros(65000), 30000, 5000, True)["snr_db"])
        with self.assertRaises(ValueError):
            read_audio(b"not a WAV")

    def test_denominator(self):
        rows = [dict(receiver="R01", band="40m", utc=NOW.strftime(UTC), outcome=o)
                for o in ("exact", "exact", "detected_only", "miss", "excluded", "missing")]
        group, = aggregate(rows)
        self.assertEqual((group["delivery"], group["valid"]), (0.5, 4))
        low, high = group["wilson95_independent"]
        self.assertTrue(low < 0.5 < high)
        self.assertIsNone(next(aggregate(rows[-2:]))["wilson95_independent"])

    def test_priority_dwell_missing_and_future_data(self):
        data = {"bands": {band: dict(center_hz=hz, visits=[dict(quality="used",
                median_dbm=level, last_utc=NOW.strftime(UTC))]) for band, hz, level in
                [("20m", 14106500, -99), ("40m", 7100000, -97)]}}
        weather = dict(fof2_mhz=8, confidence=1)
        self.assertEqual(rank(data, NOW, [(NOW, weather)], [])["selected"], "40m")
        self.assertEqual(rank(data, NOW, [(NOW + LEAD, weather)], [])["selected"], "20m")
        self.assertEqual(rank(data, NOW, [], [], "40m")["selected"], "40m")
        self.assertIsNone(rank(data, NOW + timedelta(hours=2), [], [])["selected"])
        self.assertIsNone(rank(data, NOW, [(NOW - timedelta(hours=1), weather)],
                               [])["ionosphere"])

    def test_72_hours_without_files(self):
        data = plan()
        slot = data["slots"][0]
        data["slots"] = [dict(slot, token=f"H{i:08}", utc=(NOW + timedelta(hours=i)).strftime(UTC))
                         for i in range(72)]
        save(self.root / "plan.json", data)
        now = [NOW]

        def advance(_):
            now[0] += timedelta(hours=1)

        rows = run(self.root, Path(__file__), True, lambda: now[0], advance)
        self.assertEqual(len(rows), 72)
        self.assertTrue(all(r["outcome"] == "excluded" for r in rows))
        save(self.root / "plan.json", plan())
        with self.assertRaises(ValueError):
            run(self.root, Path(__file__))

    @unittest.skipUnless(os.getenv("LINKWISE_TEST_BINARY"), "set LINKWISE_TEST_BINARY")
    def test_full_modem(self):
        path = self.root / "demo"
        binary = Path(os.environ["LINKWISE_TEST_BINARY"])
        fixture(path, binary)
        def clock():
            return NOW + timedelta(days=1)

        with self.assertRaises(FileExistsError):
            prepare(path, binary, TOKEN)
        rows = run(path, binary, clock=clock)
        self.assertEqual([r["outcome"] for r in rows],
                         ["exact", "detected_only", "miss", "excluded", "missing"])
        self.assertEqual(rows[0]["offset_hz"], 0)
        saved = (path / "report.json").read_bytes()
        run(path, binary, clock=clock)
        self.assertEqual((path / "report.json").read_bytes(), saved)
        visit = path / "visits" / TOKEN
        meta = visit / "R01" / "capture.json"
        original = load_json(meta)
        for change in (dict(uncertainty_ms=251), dict(mode="LSB"), dict(overload=True),
                       dict(dial_hz=7100000), dict(fixed_gain=False), dict(continuous=False)):
            save(meta, dict(original, **change))
            self.assertEqual(run(path, binary, clock=clock)[0]["outcome"], "excluded")
        save(meta, original)
        # Exercise the local monitor branch using only generated data in a temporary tree.
        mock = self.root / "monitor-check"
        mock.mkdir()
        shutil.copytree(path / "references", mock / "references")
        shutil.copytree(visit, mock / "visits" / TOKEN)
        save(mock / "plan.json", dict(plan(), kind="conducted"))
        test_visit = mock / "visits" / TOKEN
        ref = (mock / "references" / TOKEN / "reference.wav").read_bytes()
        mon = pcm(read_audio(ref)[1] * 0.8)
        (test_visit / "monitor.wav").write_bytes(mon)
        save(test_visit / "R01" / "capture.json", dict(original, kind="conducted"))
        simulated = dict(load_json(visit / "proof.json"), kind="conducted", forward_w=1,
                         reflected_w=0, continuous=True, armed_monitor=True,
                         monitor_sha256=digest(mon), release_verified=True)
        save(test_visit / "proof.json", simulated)
        self.assertEqual(run(mock, binary, clock=clock)[0]["outcome"], "exact")
        save(test_visit / "proof.json", dict(simulated, release_verified=False))
        self.assertEqual(run(mock, binary, clock=clock)[0]["outcome"], "excluded")
        audio = path / "visits" / TOKEN / "R01" / "audio.wav"
        audio.write_bytes(b"damaged")
        self.assertEqual(run(path, binary, clock=clock)[0]["outcome"], "excluded")
        evidence = path / "visits" / TOKEN / "proof.json"
        save(evidence, dict(load_json(evidence), confirmed=False))
        self.assertEqual(run(path, binary, clock=clock)[1]["outcome"], "excluded")
