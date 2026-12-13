"""Radio-free regression checks for calibration pacing and fault boundaries.

Run with Python 3.9+ from the repository root:
    python3 -m unittest discover -s rust/network/tests -p test_paced_modem.py
"""
import contextlib
import hashlib
import socket
import struct
import tempfile
import time
import unittest
from pathlib import Path

import paced_modem


class CalibrationTransportTests(unittest.TestCase):
    def test_record_arrives_after_its_pcm_duration(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            events = paced_modem.Events(root / "events.jsonl")
            a, source = socket.socketpair()
            b, destination = socket.socketpair()
            destination.settimeout(2)
            link = paced_modem.PacedLink(a, b, events, root, "test")
            samples = 2400
            record = struct.pack(">I", samples) + struct.pack("<f", 0.0) * samples
            try:
                began = time.monotonic()
                source.sendall(record)
                self.assertEqual(paced_modem.fixture.read_exact(destination, len(record)), record)
                self.assertGreaterEqual(time.monotonic() - began, samples / 48000)
            finally:
                link.stopped.set()
                for stream in (a, b, source, destination):
                    with contextlib.suppress(OSError):
                        stream.shutdown(socket.SHUT_RDWR)
                    stream.close()
                link.close()
                events.close()

    def test_lost_sync_preserves_progress_and_checks_fragmented_exact_proof(self):
        with tempfile.TemporaryDirectory() as temporary:
            events = paced_modem.Events(Path(temporary) / "events.jsonl")
            data, modem = socket.socketpair()
            modem.settimeout(2)
            proof = b"SYNC" + hashlib.sha256(b"wire object").hexdigest().encode()
            proxy = paced_modem.Proxy(data, events, "receiver", 8, proof)
            host, port = proxy.address.rsplit(":", 1)
            peer = socket.create_connection((host, int(port)))
            try:
                peer.sendall(b"\x00\x00\x00\x00\x00\x00\x00\x80" + proof[:7])
                peer.sendall(proof[7:])
                self.assertTrue(proxy.fault.wait(2))
                self.assertEqual(paced_modem.fixture.read_exact(modem, 8),
                                 b"\x00\x00\x00\x00\x00\x00\x00\x80")
                self.assertEqual(proxy.dropped, proof)
                self.assertIsNone(proxy.error)
                modem.settimeout(0.02)
                with self.assertRaises(socket.timeout):
                    modem.recv(1)
            finally:
                proxy.close()
                peer.close()
                data.close()
                modem.close()
                events.close()


if __name__ == "__main__":
    unittest.main()
