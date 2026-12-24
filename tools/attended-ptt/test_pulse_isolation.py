"""Synthetic checks only. No hardware, PulseAudio or udev access."""

from pathlib import Path
import unittest
from unittest.mock import patch

import pulse_isolation as isolation


class Isolation(unittest.TestCase):
    def test_rule(self):
        path = "platform-test-usb-0:4.1:1.0"
        rule = isolation.rule(path)
        for match in ('ENV{ID_PATH}=="' + path + '"', 'ATTRS{idVendor}=="08bb"',
                      'ATTRS{idProduct}=="2901"', 'ENV{PULSE_IGNORE}="1"',
                      'SUBSYSTEM=="sound"', 'KERNEL=="card[0-9]*"'):
            self.assertIn(match, rule)
        for bad in ("", "*", "usb\n", 'usb", RUN+="test'):
            with self.assertRaises(ValueError):
                isolation.rule(bad)

    def test_absent_or_mismatched_port_cannot_start_service(self):
        card = Path("/sys/class/sound/card0")
        for entry in ({"ID_PATH": "usb"}, {"ID_PATH": "usb", "PULSE_IGNORE": "0"},
                      {"ID_PATH": "moved", "PULSE_IGNORE": "1"}):
            with patch.object(isolation, "properties", side_effect=[{"ID_PATH": "usb"}, entry]), \
                    patch.object(isolation, "run") as run, self.assertRaises(ValueError):
                try:
                    isolation.verify(card)
                finally:
                    run.assert_not_called()

    def test_inventory(self):
        for cards, sink, source, allowed in (
            ('alsa.card = "1"', 'alsa_output.desktop', 'desktop', True),
            ('alsa.card = "0"', 'alsa_output.desktop', 'desktop', False),
            ('alsa.card = "1"', 'alsa_output.Burr-Brown', 'desktop', False),
            ('alsa.card = "1"', 'alsa_output.desktop', 'Burr-Brown', False),
            ('alsa.card = "1"', 'auto_null', 'desktop', False),
        ):
            with patch.object(isolation, "run", side_effect=[sink, cards, source, 'active', '1234']):
                if allowed:
                    self.assertEqual(isolation.inventory(Path("card0"))["activation"], "1234")
                else:
                    with self.assertRaises(ValueError):
                        isolation.inventory(Path("card0"))
