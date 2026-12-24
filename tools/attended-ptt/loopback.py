"""Offline BW500 player test and optional read-only Jetson mixer watch. See LOOPBACK.md."""

import argparse
import array
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import time
import wave

from station import waveform

COUNT = 258048
TOKEN = "H1BAC0001"
HERE = Path(__file__).resolve().parent


def wav(pcm):
    data = io.BytesIO()
    with wave.open(data, "wb") as writer:
        writer.setparams((1, 2, 48000, 0, "NONE", ""))
        writer.writeframes(pcm)
    return data.getvalue()


def reference(modem):
    raw = subprocess.run(
        [modem, "encode-frame", "1", "153", "-", "-", "pcm-f32le"],
        input=TOKEN.encode(), stdout=subprocess.PIPE, timeout=30, check=True, env={}
    ).stdout
    if len(raw) != COUNT * 4:
        raise ValueError("unexpected BW500 length")
    return wav(array.array("h", (round(x * 32767) for x in array.array("f", raw))).tobytes())


def build(root):
    # Never accept a player path. A station player would open a physical PCM.
    player = root / "virtual"
    subprocess.run(
        ["/usr/bin/cc", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror",
         HERE / "loopback_player.c", "-lasound", "-o", player],
        check=True, timeout=30, env={"PATH": "/usr/bin:/bin"}
    )
    return player


def capture(player, pcm):
    with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryFile() as stream:
        stream.write(pcm)
        stream.seek(0)
        fd = stream.fileno()
        proc = subprocess.run(
            [player, str(os.getpid()), str(fd)], cwd=directory, input=b"G",
            stdout=subprocess.PIPE, pass_fds=(fd,), check=True, env={}, timeout=10
        )
        if proc.stdout[:1] != b"R":
            raise ValueError("missing player readiness")
        progress = list(struct.iter_unpack("=QQ", proc.stdout[1:]))
        last = previous = 0
        for stamp, frames in progress[:-1]:
            if stamp < previous or not 0 < frames - last <= 256:
                raise ValueError("discontinuous player progress")
            previous, last = stamp, frames
        if last != COUNT or progress[-1][1] != 0 or progress[-1][0] < previous:
            raise ValueError("missing player drain")
        return (Path(directory) / "returned.s16").read_bytes()


def compare(pcm, returned):
    expected = memoryview(pcm).cast("h")
    actual = memoryview(returned).cast("h")
    n = min(len(expected), len(actual))
    bad = abs(len(actual) - len(expected))
    first = None
    cross = 0
    for i, (x, y) in enumerate(zip(expected, actual)):
        cross += x * y
        if x != y:
            bad += 1
            if first is None:
                first = i
    peak = max(map(abs, actual), default=0)
    energy = sum(x*x for x in actual)
    norm = math.sqrt(energy * sum(x*x for x in expected))
    return dict(
        returned_samples=len(actual), mismatches=bad,
        first_mismatch=n if bad and first is None else first,
        peak_counts=peak, clips=sum(abs(x) >= 32767 for x in actual),
        peak_dbfs=round(20 * math.log10(peak / 32768), 4) if peak else None,
        rms_dbfs=round(10 * math.log10(energy / len(actual) / 32768**2), 4) if energy else None,
        correlation=round(cross / norm, 12) if norm else None,
    )


def trial(modem, player, data, gain, *, token=TOKEN):
    # Apply the actual supervised gain/scaling and reference decode checks.
    profile = dict(sha256=hashlib.sha256(data).hexdigest(), gain_permille=gain * 10,
                   frame_id=token, purpose="dummy-sweep")
    pcm = waveform(profile, data, modem) if gain else bytes(2 * COUNT)
    returned = capture(player, pcm)
    metrics = compare(pcm, returned)
    decoded = None
    if gain:
        profile.update(sha256=hashlib.sha256(wav(returned)).hexdigest(), gain_permille=1000)
        try:
            waveform(profile, wav(returned), modem)
            decoded = True
        except (ValueError, subprocess.CalledProcessError):
            decoded = False
    return dict(gain_percent=gain, decoded=decoded, **metrics)


def mixer_values(text):
    volume = re.search(r"^  : values=(\d+),(\d+)$", text, re.M)
    switch = re.search(r"^  : values=(on|off)$", text, re.M)
    if (not volume or not switch or "dBminmax-min=-128.00dB,max=0.00dB" not in text
            or "min=0,max=128,step=0" not in text):
        raise ValueError("unexpected playback controls")
    levels = [int(x) - 128 for x in volume.groups()]
    if max(levels) > 0:
        raise ValueError("invalid level")
    return *levels, switch[1] == "off"


def observe():
    # Avoid ALSA defaults and Pulse clients. Even a status query can start PulseAudio.
    try:
        card, = [p for p in Path("/proc/asound").glob("card[0-9]*")
                 if (p / "usbid").exists() and (p / "usbid").read_text().strip() == "08bb:2901"]
        text = subprocess.run(
            ["/usr/bin/amixer", "-c", card.name[4:], "contents"], env={"LC_ALL": "C"},
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=1, check=True
        ).stdout
        blocks = re.split(r"^numid=", text, flags=re.M)
        selected = [next(b for b in blocks if b.startswith(header)) for header in
                    ("3,iface=MIXER,name='PCM Playback Switch'",
                     "4,iface=MIXER,name='PCM Playback Volume'")]
        left, right, muted = mixer_values("\n".join(selected))
        owner = (card / "pcm0p/sub0/status").read_text()
        if (card / "usbid").read_text().strip() != "08bb:2901":
            raise ValueError("codec changed")
    except (StopIteration, OSError, subprocess.SubprocessError, ValueError):
        return None, None, None, "unknown"
    if owner.strip() == "closed":
        return left, right, muted, "closed"
    pid = re.search(r"owner_pid\s*:\s*(\d+)", owner)
    if pid:
        try:
            name = Path("/proc", pid[1], "comm").read_text().strip()
            return left, right, muted, "pulseaudio" if name == "pulseaudio" else "other"
        except OSError:
            pass
    return left, right, muted, "unknown"


def record(watch, elapsed, reading):
    left, right, muted, owner = reading
    current = dict(left_db=left, right_db=right, muted=muted, playback_owner=owner)
    if not watch:
        watch.update(polls=0, missing=0, gain_changes=0, mute_changes=0,
                     zero_db_polls=0, dropped_events=0, events=[])
    watch["polls"] += 1
    watch["missing"] += left is None
    watch["zero_db_polls"] += left == right == 0
    previous = watch.get("latest", {})
    if left is not None and previous.get("left_db") is not None:
        watch["gain_changes"] += (left, right) != (previous["left_db"], previous["right_db"])
        watch["mute_changes"] += muted != previous["muted"]
    latest = dict(elapsed_ms=elapsed, **current)
    if any(previous.get(k) != v for k, v in current.items()):
        events = watch["events"]
        if len(events) == 32:
            events.pop(1)  # preserve the baseline
            watch["dropped_events"] += 1
        events.append(latest)
    watch["latest"] = latest


def publish(path, trials, mixer, complete):
    report = dict(version=1, rate_hz=48000, expected_samples=COUNT, trials=trials,
                  observed_utc_ms=time.time_ns() // 1000000, mixer=mixer, complete=complete)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as out:
        json.dump(report, out, allow_nan=False)
        out.write("\n")
    os.replace(out.name, path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--modem", type=Path, required=True, help="trusted Linkwise binary")
    parser.add_argument("--out", type=Path, required=True, help="new JSON file in a private directory")
    parser.add_argument("--watch-seconds", type=int, default=0,
                        help="passively sample a single PCM2901 after the virtual trials (1-300 s)")
    args = parser.parse_args()
    if sys.byteorder != "little" or not 0 <= args.watch_seconds <= 300:
        parser.error("requires little-endian host and 0-300 seconds")
    if args.out.exists() or args.out.is_symlink():
        parser.error("choose a new output file")
    modem = args.modem.resolve(strict=True)
    with tempfile.TemporaryDirectory() as directory:
        player = build(Path(directory))
        data = reference(modem)
        trials = [trial(modem, player, data, gain) for gain in (0, 5, 10, 20, 40)]
    mixer = None
    if args.watch_seconds:
        mixer = {}
        start = time.monotonic()
        update = start
        while True:
            sample = observe()
            now = time.monotonic()
            record(mixer, round(1000 * (now - start)), sample)
            if now - start >= args.watch_seconds:
                break
            if now >= update:
                publish(args.out, trials, mixer, False)
                update = now + 1
            time.sleep(0.2)
    publish(args.out, trials, mixer, True)
    if any(t["mismatches"] or t["clips"] or t["decoded"] is False for t in trials):
        return 1
    if mixer and mixer["missing"]:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
