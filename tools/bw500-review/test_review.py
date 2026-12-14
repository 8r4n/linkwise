"""Exercise the real result writer with the transport replaced in-process."""
from contextlib import redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from review import review


spec = spec_from_file_location("interop", Path(__file__).resolve().parents[1] / "test-vara-interop.py")
interop = module_from_spec(spec)
spec.loader.exec_module(interop)


class Tests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.modem = self.root / "test-modem"
        self.profile = self.root / "test-profile"
        self.modem.write_bytes(b"synthetic")
        self.profile.write_bytes(b"fixture")
        self.number = 0

    def trial(self, side="linkwise", kind="final", fail=False, burst_index=None):
        self.number += 1
        number = burst_index or self.number
        path = self.root / str(self.number)
        role = "linkwise-caller" if side == "stock" else "linkwise-responder"
        args = ["fixture", role, str(path), "--modem", str(self.modem), "--profile",
                str(self.profile), "--payload-length", "200", "--verify-disconnect",
                f"--drop-{side}-ack", kind]

        def synthetic(trial):
            if fail:
                raise interop.BenchFault("synthetic interruption")
            _, first, reply, second = trial.exchange_payloads()
            trial.expected_streams = [reply, first + second]
            trial.received = trial.expected_streams
            trial.phase = "first delivery"
            intermediate = kind == "intermediate"
            if side == "stock":
                trial.received = [reply, first[:43] if intermediate else first]
                samples = 24000 if intermediate else 30000
                drop = trial.drop_stock_ack
            else:
                trial.commands[0].extend(b"BUFFER 43\r")
                samples = 16416 if intermediate else 22560
                drop = trial.drop_linkwise_ack
            pcm = bytes([number]) * (samples * 4)
            trial.save_burst(1, number, pcm)
            self.assertTrue(drop(1, number, pcm))
            trial.received = trial.expected_streams
            trial.phase = "disconnect"
            trial.disconnected = [True, True]
            trial.log("PASS", "200 + 6 + 200 exact bytes")

        with patch("sys.argv", args), patch.object(interop.Trial, "run", synthetic), \
                patch("socket.socket", side_effect=AssertionError), redirect_stdout(StringIO()):
            self.assertEqual(interop.main(), int(fail))
        return path

    def test_matrix_and_public_output(self):
        folders = [self.trial(side, kind) for _ in range(3)
                   for side in ("stock", "linkwise") for kind in ("intermediate", "final")]
        result = review(folders)
        self.assertEqual(len(result["attempts"]), 12)
        self.assertEqual([r["current"] for r in result["rows"].values()], [3] * 4)
        self.assertFalse(result["sign_off"])
        for private in (*interop.DEFAULT_CALLSIGNS, str(self.root)):
            self.assertNotIn(private, json.dumps(result))

    def test_interruption_resets_one_streak(self):
        row = review([self.trial(), self.trial(), self.trial(fail=True),
                      self.trial()])["rows"]["linkwise-final"]
        self.assertEqual(row, {"attempts": 4, "current": 1, "longest": 2})

    def test_repeated_or_copied_trial(self):
        import shutil
        folder = self.trial()
        for second in (folder, shutil.copytree(folder, self.root / "copy")):
            with self.assertRaises(ValueError):
                review([folder, second])

    def test_directional_data_and_injection_proof(self):
        for name in ("dropped.f32", "received-0.bin", "received-1.bin", "transcript.log",
                     "responder-07.f32"):
            folder = self.trial(burst_index=7)
            artifact = folder / name
            artifact.write_bytes(b"x" * artifact.stat().st_size)
            with self.assertRaises(ValueError, msg=name):
                review([folder])

    def test_reject_ambiguous_or_changed_manifest(self):
        base = self.trial()
        for key, value in [("modem_sha256", "e" * 64), ("profile_sha256", "a" * 64),
                           ("verify_disconnect", False), ("fault_injected", False),
                           ("case", "linkwise-caller"), ("bandwidth", 2300),
                           ("disconnect_confirmed", [True, 1]), ("received_sha256", [])]:
            path = self.trial()
            manifest = path / "result.json"
            record = json.loads(manifest.read_bytes())
            record[key] = value
            manifest.write_text(json.dumps(record))
            with self.assertRaises(ValueError, msg=key):
                review([base, path])

    def test_duplicate_key_and_missing_file(self):
        folder = self.trial()
        manifest = folder / "result.json"
        manifest.write_text('{"result": "fail", ' + manifest.read_text()[1:])
        with self.assertRaises(ValueError):
            review([folder])
        manifest.unlink()
        with self.assertRaises(ValueError):
            review([folder])


if __name__ == "__main__":
    unittest.main()
