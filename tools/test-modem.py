#!/usr/bin/env python3
"""Fetch pinned reference audio, verify it, and run all Rust tests including replay."""

import argparse
import importlib.util
import os
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parent.parent
REVISION = "952f79245240132f4af209afbad1f4b2ba256613"
SOURCE = (
    f"https://raw.githubusercontent.com/sstjohn/hfmodem/{REVISION}/"
    "packages/hfmodem/hfmodem/tests/kestrel/fixtures/bw500-low-levels/"
)
FILES = {
    "provenance.json": "002d03b14a3711430c30f9eecf3c73683664382a7ddb33ca61bfb5c52354e1a4",
    "bw500-level1-arm1.wav": "df1a22c065afccf01daa6e342590c1f7c251c197c5b09816c909aa0f6d69f311",
    "bw500-level1-arm2.wav": "e596bb2fc1a1b37be65e7f2e2ef95d1d8ef00ca1ed66af12a77a4dad202522a3",
    "bw500-level2-arm1.wav": "407cddd522840044094d9a47cd1a7a9752801ce1fb1f89ec9d981d4601c48ce3",
    "bw500-level2-arm2.wav": "990e7298553ac88a763debd8e9564a3ef074047405a2e1a0f2bec3f26d82a911",
    "bw500-level1-two-frames.wav": "49362d3b65662df303afd84932f2685d772c047985a6a7c209d876538613029f",
}
OFDM_SOURCE = (
    "https://raw.githubusercontent.com/sstjohn/hfmodem/"
    "f6b6cf4e07eac6f5d33b631b94b048847bac3658/site/recordings/audio/"
)
OFDM_RECORDING = "vara-ofdm-k5dat-0930.flac"
OFDM_SHA256 = "9e962f2e070ec0f7d957b020c0b637a0afacac04c89b1586d31ed5c96a98b17b"
TONE_SOURCE = (
    "https://raw.githubusercontent.com/sstjohn/hfmodem/"
    "f6b6cf4e07eac6f5d33b631b94b048847bac3658/packages/hfmodem/hfmodem/tests/kestrel/"
    "fixtures/va2ops-retries-1108/"
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio-device", action="store_true", help="also test the optional CPAL input backend")
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location("modem_profile", ROOT / "tools/fetch-modem-profile.py")
    profile_tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(profile_tool)
    destination = ROOT / "reference/vara/fixtures/bw500"
    destination.mkdir(parents=True, exist_ok=True)
    for name, expected in FILES.items():
        profile_tool.fetch_verified(destination / name, SOURCE + name, expected)
    ofdm_recording = profile_tool.fetch_verified(
        destination / OFDM_RECORDING, OFDM_SOURCE + OFDM_RECORDING, OFDM_SHA256,
    )
    profile = profile_tool.fetch_profile()
    tone_profile = profile_tool.fetch_tone_profile()
    tone_recording = profile_tool.fetch_verified(
        tone_profile.parent / "level6.wav", TONE_SOURCE + "level6.wav",
        "073a3968bbda52ea2ea70ff6344ae94e80203339f9bc86bc37e5c30d6074167b",
    )
    wide_tone_recording = profile_tool.fetch_verified(
        tone_profile.parent / "w9ssj-ns0a.flac",
        f"{profile_tool.RAW}/{profile_tool.TONE_REVISION}/site/examples/vara-send/audio/monitor.flac",
        "350e4d8da638ec9fcf7bcb83f287a8b39bff94cd65d685f9b35ca00af2bb50c0",
    )
    environment = dict(
        os.environ,
        LINKWISE_BW500_FIXTURES=str(destination),
        LINKWISE_BW500_PROFILE=str(profile),
        LINKWISE_BW500_OFDM_FIXTURE=str(ofdm_recording),
        LINKWISE_BW500_TONE_PROFILE=str(tone_profile),
        LINKWISE_BW500_TONE_L6_FIXTURE=str(tone_recording),
        LINKWISE_WIDE_TONE_FIXTURE=str(wide_tone_recording),
    )
    command = ["cargo", "test", "--locked"]
    if args.audio_device:
        command += ["--features", "audio-device"]
    # Only opt into replays whose inputs this helper prepares.
    for selection in (
        [],
        ["--test", "bw500_replay", "--", "--ignored", "--exact", "decodes_published_bw500_payloads"],
        ["--test", "bw500_waveform", "--", "--ignored"],
        ["--test", "bw500_ofdm", "--", "--ignored", "--exact", "decodes_published_bw500_level7_monitor"],
        ["--lib", "modem::bw500_tone::tests", "--", "--ignored"],
        ["--test", "bw500_tone", "--", "--ignored"],
        ["--test", "bw500_connected", "--", "--ignored"],
    ):
        subprocess.run(command + selection, cwd=ROOT / "rust", env=environment, check=True)


if __name__ == "__main__":
    try:
        main()
    except ValueError as error:
        raise SystemExit(str(error)) from None
