"""Generate the local PCM2901 rule or exercise one PulseAudio cold start. See LOOPBACK.md."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import subprocess
import time

from ic7200 import devices, require
from loopback import observe, record


def run(*args):
    return subprocess.check_output(args, text=True, timeout=5).strip()


def properties(card):
    data = run("udevadm", "info", "-q", "property", "-p", str(card))
    return dict(line.split("=", 1) for line in data.splitlines() if "=" in line)


def rule(path):
    require(re.fullmatch(r"[A-Za-z0-9_.:-]+", path), "missing or unsafe USB path")
    return (
        "# IC-7200 PCM2901 on its verified USB port. Keep ALSA available.\n"
        'ACTION=="add|change", SUBSYSTEM=="sound", KERNEL=="card[0-9]*", '
        f'ENV{{ID_PATH}}=="{path}", ATTRS{{idVendor}}=="08bb", '
        'ATTRS{idProduct}=="2901", ENV{PULSE_IGNORE}="1"'
    )


def verify_card(card, path):
    info = properties(card)
    require(info.get("ID_PATH") == path and info.get("PULSE_IGNORE") == "1",
            "missing PULSE_IGNORE or changed port")
    require(devices()[1] == card, "paired device changed")


def service():
    return run("systemctl", "--user", "show", "-p", "ActiveState", "--value", "pulseaudio.service")


def inventory(card):
    # This starts the user's server via its socket. Never use as a passive probe.
    sinks = run("pactl", "list", "short", "sinks")
    cards = run("pactl", "list", "cards")
    sources = run("pactl", "list", "short", "sources")
    require(service() == "active", "local service did not start")
    require(sinks and sources and "alsa_output." in sinks, "desktop audio missing")
    require(not re.search(r'alsa\.card\s*=\s*"' + card.name[4:] + '"', cards)
            and "Burr-Brown" not in cards + sinks + sources, "codec visible to PulseAudio")
    return dict(sinks=len(sinks.splitlines()), sources=len(sources.splitlines()),
                activation=run("systemctl", "--user", "show", "-p", "ActiveEnterTimestampMonotonic",
                               "--value", "pulseaudio.service"))


def verify(card):
    path = properties(card).get("ID_PATH", "")
    rule(path)
    verify_card(card, path)
    require(service() == "inactive", "wait for service idle exit")
    require(run("systemctl", "--user", "is-active", "pulseaudio.socket") == "active",
            "expected PulseAudio socket")
    watch = {}
    start = time.monotonic()

    def sample():
        reading = observe()
        record(watch, round(1000 * (time.monotonic() - start)), reading)
        require(reading == (-20, -20, False, "closed"), "gain, mute or playback owner changed")
        require((Path("/proc/asound") / card.name / "pcm0c/sub0/status").read_text().strip()
                == "closed", "capture open")

    try:
        sample()
        while time.monotonic() - start < 5:
            time.sleep(0.08)
            sample()
        verify_card(card, path)
        require(service() == "inactive", "service started during baseline")
        trigger = time.monotonic()
        with ThreadPoolExecutor(max_workers=1) as executor:
            job = executor.submit(inventory, card)
            while not job.done():
                sample()
            desktop = job.result()
        while time.monotonic() - trigger < 25:
            sample()
            time.sleep(0.1)
        require(service() == "inactive", "idle exit unconfirmed")
        verify_card(card, path)
        sample()
        print(json.dumps(dict(watch=watch, desktop=desktop, passed=True)))
    except Exception:
        print(json.dumps(dict(watch=watch, passed=False)))
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("rule", "verify"))
    selected = parser.parse_args().action
    paired = devices()[1]
    if selected == "rule":
        print(rule(properties(paired).get("ID_PATH", "")))
    else:
        verify(paired)
