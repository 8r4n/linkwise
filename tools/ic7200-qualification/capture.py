#!/usr/bin/env python3
"""Capture bounded receive-only WAV clips from a named ALSA input.

Requires Linux, Python 3.8+, and ALSA arecord. Run as the intended radio account:
  python3 capture.py --output /home/agent/qualification/captures-new
  python3 capture.py --seconds 5 --clips 3 --context receiver-context.json \
      --output /home/agent/qualification/captures-another-new

Default input is hw:CARD=CODEC,DEV=0, PCM16 little endian, 48 kHz, two channels.
The tool runs arecord only: no audio output, CAT, PTT, tuning or service changes.
The optional context JSON is copied as supplied provenance, not certified by
this tool. Use readback evidence and independent operator observations for it.

Creates a NEW private output directory, numbered WAVs and capture-index.json.
An existing directory is refused. Each result includes timing, exact command,
return code, bounded recorder errors, format/frame count, full PCM payload
validation and SHA-256. The index also hashes this capture script. A failed or
timed-out clip stops the series; incomplete audio is never called clear.
No occupancy predictions or ground-truth labels are generated here. Keep
recordings private and review/label them independently before constructing the
separate occupancy evaluator's manifest. This is tuned input audio, not a
calibrated RF measurement, wideband survey, or transmit qualification.
"""
import argparse
import datetime
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import wave

MAX_STDERR_BYTES = 8192
MAX_WAV_HEADER_BYTES = 65536


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as source:
        for part in iter(lambda: source.read(65536), b''):
            digest.update(part)
    return digest.hexdigest()


def validate_wav(path, seconds):
    """Validate and hash identical bounded bytes, including the entire PCM body."""
    frames = seconds * 48000
    expected_bytes = frames * 2 * 2
    limit = expected_bytes + MAX_WAV_HEADER_BYTES
    # A bounded read also catches files that grow after stat; never read an
    # arbitrary recorder output into memory merely to hash or trust its header.
    with path.open('rb') as source:
        raw = source.read(limit + 1)
    if len(raw) > limit:
        return {'wav_valid': False, 'wav_error': 'WAV exceeds bounded size limit'}
    result = {'sha256': hashlib.sha256(raw).hexdigest(), 'wav_valid': False}
    try:
        with wave.open(io.BytesIO(raw), 'rb') as source:
            actual = {'sample_rate_hz': source.getframerate(),
                      'channels': source.getnchannels(),
                      'sample_width_bytes': source.getsampwidth(),
                      'frames': source.getnframes(), 'compression': source.getcomptype()}
            result['observed_wav'] = actual
            expected = {'sample_rate_hz': 48000, 'channels': 2,
                        'sample_width_bytes': 2, 'frames': frames, 'compression': 'NONE'}
            if actual != expected:
                result['wav_error'] = 'WAV format or frame count differs from requested capture'
                return result
            payload = source.readframes(frames)
            result['validated_pcm_bytes'] = len(payload)
            if len(payload) != expected_bytes:
                result['wav_error'] = 'WAV PCM payload is truncated'
                return result
    except (wave.Error, EOFError, OSError):
        result['wav_error'] = 'WAV header unavailable or malformed'
        return result
    result['wav_valid'] = True
    return result


def recorder_errors(value):
    raw = value.encode('utf-8', 'replace') if isinstance(value, str) else (value or b'')
    return {'stderr': raw[:MAX_STDERR_BYTES].decode('utf-8', 'replace'),
            'stderr_truncated': len(raw) > MAX_STDERR_BYTES,
            # Scan before truncating retained output; late xrun text still
            # invalidates continuity even when its bytes cannot all be retained.
            'recorder_reported_gap': bool(re.search(
                rb'overrun|underrun|xrun|recover|suspend|I/O error', raw, re.I))}


def utc():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--device', default='hw:CARD=CODEC,DEV=0')
    parser.add_argument('--seconds', type=int, default=5)
    parser.add_argument('--clips', type=int, default=3)
    parser.add_argument('--interval-seconds', type=float, default=0.25,
                        help='Gap between complete clips for device release, 0-5 seconds')
    parser.add_argument('--context', type=Path)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 30 or not 1 <= args.clips <= 12:
        parser.error('seconds must be 1-30 and clips 1-12')
    if not 0 <= args.interval_seconds <= 5:
        parser.error('interval must be 0-5 seconds')
    if args.output.exists():
        parser.error('output directory already exists; choose a new directory')
    if not args.device or args.device.startswith('-'):
        parser.error('invalid input device')
    recorder = shutil.which('arecord')
    if recorder is None:
        parser.error('ALSA arecord is not installed')
    context = json.loads(args.context.read_text()) if args.context else None
    os.umask(0o077)
    args.output.mkdir(parents=True, mode=0o700)
    report = {'schema_version': 1, 'evidence_kind': 'physical_receive',
              'capture_tool_sha256': file_sha256(__file__),
              'input_only': True, 'radio_control_attempted': False,
              'device': args.device, 'sample_rate_hz': 48000, 'channels': 2,
              'sample_width_bytes': 2, 'selected_analysis_channel': 0,
              'supplied_receiver_context': context,
              'context_independently_verified_by_capture_tool': False,
              'labels': 'Not generated; independent review is required', 'clips': []}
    failed = False
    for number in range(1, args.clips + 1):
        if number > 1:
            time.sleep(args.interval_seconds)
        name = 'receive-%02d.wav' % number
        target = args.output / name
        command = [recorder, '--quiet', '--device=' + args.device,
                   '--format=S16_LE', '--rate=48000', '--channels=2',
                   '--file-type=wav', '--duration=' + str(args.seconds), str(target)]
        row = {'capture_id': 'receive-%02d' % number, 'wav': name,
               'command': command, 'started_at_utc': utc()}
        start = time.monotonic()
        try:
            process = subprocess.run(command, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     timeout=args.seconds + 8)
            row.update(exit_code=process.returncode, timed_out=False)
            row.update(recorder_errors(process.stderr))
        except subprocess.TimeoutExpired as error:
            row.update(exit_code=None, timed_out=True,
                       timeout_reason='Recorder exceeded its bounded deadline')
            row.update(recorder_errors(error.stderr))
        row.update(ended_at_utc=utc(),
                   elapsed_seconds=round(time.monotonic() - start, 6))
        row['continuous'] = (row['exit_code'] == 0 and not row['timed_out']
                             and not row['recorder_reported_gap'])
        row['completed'] = row['continuous']
        if target.is_file():
            try:
                row.update(validate_wav(target, args.seconds))
                row['completed'] = row['completed'] and row['wav_valid']
            except OSError:
                row['completed'] = False
                row['wav_error'] = 'WAV could not be read'
        else:
            row['completed'] = False
        report['clips'].append(row)
        (args.output / 'capture-index.json').write_text(json.dumps(report, indent=2) + '\n')
        if not row['completed']:
            failed = True
            break
    print(str(args.output / 'capture-index.json'))
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
