"""All USB and network access is simulated, including error paths."""

from contextlib import redirect_stderr
from io import StringIO
import json
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

import apc_cutoff as apc


class Server:
    def __init__(self):
        self.sent = []
        self.pending = b""
        self.variables = {
            "driver.name": "usbhid-ups", "ups.vendorid": "051d",
            "ups.productid": "0002", "ups.model": "Back-UPS ES 550 ",
            "ups.serial": "TEST0123456", "ups.status": "OL CHRG",
        }
        self.commands = "CMD bench load.off.delay\nCMD bench load.off\n"
        self.after_password = lambda: None
        self.auth = "OK"
        self.answer = "OK"
        self.ups = 'UPS bench "UPS"\n'

    def sendall(self, raw):
        line = raw.decode().rstrip("\n")
        self.sent.append(line)
        if line == "LIST UPS":
            response = "BEGIN LIST UPS\n" + self.ups + "END LIST UPS"
        elif line.startswith("GET VAR bench "):
            key = line.split()[-1]
            response = 'VAR bench %s "%s"' % (key, self.variables[key])
        elif line == "LIST CMD bench":
            response = "BEGIN LIST CMD bench\n" + self.commands + "END LIST CMD bench"
        elif line == "USERNAME bench_cut":
            response = "OK"
        elif line == "PASSWORD " + "a" * 32:
            self.after_password()
            response = self.auth
        elif line == "INSTCMD bench load.off":
            if self.answer is None:
                raise socket.timeout()
            response = self.answer
        else:
            raise AssertionError("Unexpected protocol request")
        self.pending += (response + "\n").encode()

    def recv(self, size):
        chunk, self.pending = self.pending[:7], self.pending[7:]
        return chunk

    def settimeout(self, seconds):
        assert 0 < seconds <= 3


class CutoffTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.usb = self.base / "one"
        self.usb.mkdir()
        self.server = Server()
        for name, value in (("idVendor", "051d"), ("idProduct", "0002"),
                            ("serial", "TEST0123456")):
            (self.usb / name).write_text(value + "\n")
        self.profile = self.base / "private.json"
        self.config = dict(password="a" * 32, serial="TEST0123456", dedicated_bank=True)
        self.profile.write_text(json.dumps(self.config))
        self.profile.chmod(0o600)
        root = patch.object(apc, "USB_ROOT", self.base)
        root.start()
        self.addCleanup(root.stop)
        connect = patch.object(socket, "create_connection")
        self.connect = connect.start()
        self.connect.return_value.__enter__.return_value = self.server
        self.addCleanup(connect.stop)

    def refused(self):
        code, outcome, _ = apc.run(self.profile)
        self.assertEqual((code, outcome), (2, "no_command_sent"))
        self.assertFalse(any(s.startswith("INSTCMD") for s in self.server.sent))

    def test_inspect_never_authenticates_or_changes_state(self):
        self.assertEqual(apc.run()[:2], (0, "inspect_only"))
        self.assertTrue(all(s.startswith(("LIST ", "GET ")) for s in self.server.sent))
        self.connect.assert_called_once_with(("127.0.0.1", 3493), timeout=1)

    def test_one_off_on_mains_or_battery(self):
        for value in ("OL", "OB DISCHRG LB"):
            self.server.sent.clear()
            self.server.variables["ups.status"] = value
            self.assertEqual(apc.run(self.profile)[:2], (0, "off_request_accepted"))
            self.assertEqual(self.server.sent.count("INSTCMD bench load.off"), 1)
            self.assertEqual(self.server.sent[-1], "INSTCMD bench load.off")

    def test_missing_and_ambiguous_usb(self):
        other = self.base / "two"
        other.mkdir()
        (other / "idVendor").write_text("051d")
        self.refused()
        (other / "idVendor").unlink()
        (self.usb / "idProduct").write_text("0003")
        self.refused()
        (self.usb / "idVendor").unlink()
        self.refused()
        self.connect.assert_not_called()

    def test_wrong_or_changed_serial(self):
        (self.usb / "serial").write_text("WRONG123")
        self.refused()
        self.connect.assert_not_called()
        (self.usb / "serial").write_text("TEST0123456")
        self.server.after_password = lambda: (self.usb / "serial").unlink()
        self.refused()
        (self.usb / "serial").write_text("TEST0123456")
        self.server.after_password = lambda: self.server.variables.update({"ups.serial": "OTHER"})
        self.refused()

    def test_wrong_server_identity_or_status(self):
        for name in self.server.variables:
            with patch.dict(self.server.variables, {name: "OTHER"}):
                self.refused()
        for status in ("OFF", "OL OB", "OL FSD", "OL BYPASS", "WAIT"):
            self.server.variables["ups.status"] = status
            self.refused()
        self.server.ups += 'UPS spare "Other"\n'
        self.refused()

    def test_no_substitution_or_malformed_reply(self):
        for commands in ("CMD bench load.off.delay\nCMD bench shutdown.return\n",
                         "CMD wrong load.off\n", "ERR DATA-STALE\n",
                         "CMD bench load.off\n" * 130):
            self.server.commands = commands
            self.server.pending = b""
            self.refused()
        self.assertFalse(any(s.startswith("PASSWORD") for s in self.server.sent))

    def test_bad_permissions_symlink_or_invalid_profile(self):
        self.profile.chmod(0o644)
        self.refused()
        self.profile.chmod(0o600)
        link = self.base / "link"
        link.symlink_to(self.profile)
        self.assertEqual(apc.run(link)[0], 2)
        for change in (dict(dedicated_bank=False), dict(dedicated_bank=1),
                       dict(password="a" * 25 + "\nINSTCMD bench load.on"),
                       dict(serial=None), dict(command="load.on")):
            self.profile.write_text(json.dumps(dict(self.config, **change)))
            self.refused()
        self.connect.assert_not_called()

    def test_missing_confirmation(self):
        with patch.object(sys, "argv", ["tool", "cut", "--profile", str(self.profile)]), \
                redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            apc.main()
        self.connect.assert_not_called()

    def test_no_service_or_denied_authentication(self):
        self.connect.side_effect = ConnectionRefusedError()
        self.refused()
        self.connect.side_effect = None
        self.server.auth = "ERR ACCESS-DENIED"
        self.refused()

    def test_unknown_after_send_never_retries(self):
        for answer in (None, "ERR ACCESS-DENIED", "OKAY"):
            self.server.sent.clear()
            self.server.answer = answer
            result = apc.run(self.profile)
            self.assertEqual(result[:2], (3, "outcome_unknown"))
            self.assertEqual(self.server.sent.count("INSTCMD bench load.off"), 1)
            self.assertNotIn(self.config["password"], str(result))

    def test_stalled_connection_is_bounded(self):
        with patch.object(apc.time, "monotonic", side_effect=[0, 1, 4]):
            self.refused()


if __name__ == "__main__":
    unittest.main()
