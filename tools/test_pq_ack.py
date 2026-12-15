"""Offline checks for virtual chat failure classification and redaction."""
from pathlib import Path
import runpy
import threading
from types import SimpleNamespace
import unittest

BENCH = runpy.run_path(str(Path(__file__).with_name("test-pq-bw.py")))
Failure = BENCH["BenchFailure"]


def terminal(output=b""):
    return SimpleNamespace(changed=threading.Condition(), eof=False, output=bytearray(output),
                           process=SimpleNamespace(poll=lambda: None))


class ProgressTests(unittest.TestCase):
    def setUp(self):
        self.progress = BENCH["Progress"]()
        self.caller, self.listener = terminal(), terminal()
        self.progress.terminals = (self.caller, self.listener)

    def test_distinct_delivery_modem_ack_and_signed_receipt(self):
        self.caller.output.extend(b"Modem acknowledged queued text #2\nPeer received through #2")
        self.listener.output.extend(b"delivered")
        for term, marker, phase in (
                (self.listener, "delivered", "delivery"),
                (self.caller, "Modem acknowledged queued text #2", "modem_ack"),
                (self.caller, "Peer received through #2", "signed_receipt")):
            self.progress.expect(term, marker, phase, seconds=0)
            self.assertEqual(self.progress.phase, phase)
        self.assertFalse(self.caller.output)
        with self.assertRaisesRegex(Failure, "deadline"):
            self.progress.expect(self.caller, "Peer received through #2", "signed_receipt", 0)

    def test_failure_on_the_other_side_interrupts_a_quiet_terminal(self):
        self.listener.output.extend(b"BB2BB disconnected\nDelivery unconfirmed")
        with self.assertRaisesRegex(Failure, "client disconnected"):
            self.progress.expect(self.caller, "absent", "modem_ack", 0)
        self.assertEqual(self.progress.phase, "modem_ack")

    def test_modem_error_during_wait_does_not_need_a_pty_redraw(self):
        line = "Virtual BW500 delivery failed: virtual DATA delivery was not acknowledged"
        failure = threading.Timer(0.02, self.progress.modem_failure, ("AA1AA", line))
        failure.start()
        self.addCleanup(failure.join)
        with self.assertRaisesRegex(Failure, "modem delivery failed"):
            self.progress.expect(self.caller, "absent", "modem_ack", 2)
        self.assertEqual(self.progress.failures, {"AA1AA": line})

    def test_never_echo_terminal_tail_or_unrecognized_modem_text(self):
        secret = "example private data"
        self.caller.output.extend(secret.encode())
        with self.assertRaises(Failure) as error:
            self.progress.expect(self.caller, secret + "!", "message_proof", 0)
        self.assertNotIn(secret, str(error.exception))
        for line in (f"Virtual BW500 delivery failed: {secret}",
                     f"{secret} delivery failed: virtual DATA delivery was not acknowledged"):
            self.progress.modem_failure("AA1AA", line)
            self.assertEqual(self.progress.failures["AA1AA"], "other delivery failure")

    def test_disconnect_in_data_or_waveform_relay_stops_wait(self):
        self.progress.taps = (SimpleNamespace(error=EOFError()),)
        with self.assertRaisesRegex(Failure, "DATA relay"):
            self.progress.check()
        self.progress.taps = ()
        self.progress.relay_closed.set()
        with self.assertRaisesRegex(Failure, "waveform relay"):
            self.progress.check()

    def test_directional_offsets_compare_opposite_taps(self):
        taps = [SimpleNamespace(sent=b"12345", received=b"ab"),
                SimpleNamespace(sent=b"abc", received=b"123")]
        self.assertEqual(BENCH["data_offsets"](taps), {
            "data_sent": [5, 3], "data_received": [2, 3], "data_unreceived": [2, 1],
        })


if __name__ == "__main__":
    unittest.main()
