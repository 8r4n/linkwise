#!/usr/bin/env python3
"""Validate a pinned IC-7200 receive profile; hardware launch requires opt-in.

Python 3.8 standard library only. See docs/runtime-build.md. Default operation
verifies the trusted runtime receipt and prints the statically checked profile.
It never opens the serial device. --allow-hardware replaces this process with
foreground rigctld after checking the stable TTY's metadata and loopback port.
It does not start a service, play audio, tune, or create a public listener.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import sys

VERSION = '4.7.2'
SOURCE_SHA256 = 'ae1fcf2dbc80ea0786ea8f047b09399c3f7737d1930442f61a031708ed33e88f'
LISTEN = '127.0.0.1'
MODEL = '3061'
EXPECTED = {'ptt_type':'None', 'dcd_type':'None', 'auto_power_on':'0',
            'auto_power_off':'0', 'rts_state':'OFF', 'dtr_state':'OFF',
            'poll_interval':'0', 'cache_timeout':'0'}
CONFIG = ','.join(key+'='+value for key,value in EXPECTED.items())


class Refusal(Exception):
    pass


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda:source.read(1024*1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def verified_runtime(receipt_path):
    receipt = json.loads(receipt_path.read_text())
    if not isinstance(receipt, dict):
        raise Refusal('Runtime receipt is not an object')
    if receipt.get('hamlib_version') != VERSION:
        raise Refusal('Runtime receipt does not select Hamlib '+VERSION)
    archive_hash = receipt.get('hamlib_source_sha256')
    if archive_hash is None:
        downloads = receipt.get('downloads', [])
        if not isinstance(downloads, list) or not all(isinstance(row, dict) for row in downloads):
            raise Refusal('Runtime download records are malformed')
        matches = [row.get('sha256') for row in downloads
                   if row.get('name') == 'hamlib-'+VERSION+'.tar.gz']
        archive_hash = matches[0] if len(matches) == 1 else None
    if archive_hash != SOURCE_SHA256:
        raise Refusal('Runtime receipt does not match the repository-pinned Hamlib source hash')
    records = receipt.get('hamlib_artifacts', receipt.get('artifacts', []))
    if not isinstance(records, list) or not all(isinstance(row, dict) for row in records):
        raise Refusal('Runtime artifact records are malformed')
    binaries = {}
    for name in ['rigctl', 'rigctld']:
        rows = [row for row in records if row.get('name') == name]
        if len(rows) != 1:
            raise Refusal('Runtime receipt must contain exactly one '+name+' artifact')
        row = rows[0]
        if not isinstance(row.get('path'), str):
            raise Refusal('Recorded '+name+' path is malformed')
        path = Path(row['path'])
        if not path.is_absolute() or not path.is_file() or not os.access(str(path), os.X_OK):
            raise Refusal('Recorded '+name+' executable is unavailable')
        expected = row.get('sha256', '')
        if not isinstance(expected, str) or not re.fullmatch('[0-9a-f]{64}', expected) or sha256(path) != expected:
            raise Refusal('Recorded '+name+' binary hash does not match')
        binaries[name] = path.resolve()
    if binaries['rigctl'].parent != binaries['rigctld'].parent:
        raise Refusal('Hamlib executables do not belong to one runtime directory')
    return receipt, binaries


def checked_command(args):
    result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            universal_newlines=True, timeout=15,
                            env=dict(os.environ, LC_ALL='C'))
    if result.returncode:
        raise Refusal('Static software check failed with exit '+str(result.returncode))
    return result.stdout


def parse_static_profile(output):
    values = {key:[] for key in EXPECTED}
    current = None
    for line in output.splitlines():
        match = re.match(r'^([a-zA-Z_][a-zA-Z0-9_]*):', line)
        if match:
            current = match.group(1) if match.group(1) in values else None
        if current:
            match = re.search(r'\bValue:\s*(.*?)\s*$', line)
            if match:
                values[current].append(match.group(1))
    selected = {}
    for key, expected in EXPECTED.items():
        if values[key] != [expected]:
            raise Refusal('Static configuration did not confirm safe '+key+'='+expected)
        selected[key] = expected
    ptt = re.findall(r'^PTT type:\s*(.*?)\s*$', output, re.MULTILINE)
    if ptt != ['None']:
        raise Refusal('Static capability summary did not confirm PTT type None')
    return selected


def static_profile(binaries):
    for name in ['rigctl', 'rigctld']:
        version = checked_command([str(binaries[name]), '--version'])
        if not re.search(r'\bHamlib '+re.escape(VERSION)+r'(?:\s|$)', version):
            raise Refusal(name+' did not report Hamlib '+VERSION)
    # In pinned 4.7.2, -L alone proceeds to rig_open. With the direct model
    # and -u, dumpcaps/cleanup/exit happen before rig_open. Never use model 2.
    command = [str(binaries['rigctl']), '-m', MODEL, '-C', CONFIG,
               '-P', 'NONE', '-D', 'NONE', '-L', '-u']
    return parse_static_profile(checked_command(command))


def serial_metadata(path):
    if not path.is_absolute() or path.parent != Path('/dev/serial/by-id') or not path.is_symlink():
        raise Refusal('Serial selection must be one existing /dev/serial/by-id symlink')
    target = path.resolve(strict=True)
    info = target.stat()
    if target.parent != Path('/dev') or not stat.S_ISCHR(info.st_mode):
        raise Refusal('Serial target is not a /dev character device')
    # Verify kernel TTY registration without opening the device or toggling lines.
    tty_identity = Path('/sys/class/tty')/target.name/'dev'
    try:
        registered = tty_identity.read_text().strip()
    except OSError:
        raise Refusal('Serial target has no readable kernel TTY identity')
    if registered != str(os.major(info.st_rdev))+':'+str(os.minor(info.st_rdev)):
        raise Refusal('Serial target does not match its kernel TTY identity')
    if not os.access(str(target), os.R_OK | os.W_OK):
        raise Refusal('Current account lacks read/write permission on the serial TTY')
    return {'by_id':str(path), 'target':str(target), 'kernel_tty_identity':registered,
            'mode':oct(stat.S_IMODE(info.st_mode)), 'gid':info.st_gid,
            'read_write_permission_check':True}


def check_port_free(port):
    # Bind only, never listen or connect to the existing backend. Closing this
    # preflight socket cannot reserve the port atomically for a different program.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((LISTEN, port))
        except OSError:
            raise Refusal('Loopback port is unavailable; refusing a second backend')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime-receipt', required=True, type=Path,
                        help='Trusted receipt from the pinned runtime build')
    parser.add_argument('--serial-by-id', required=True, type=Path,
                        help='Stable IC-7200 /dev/serial/by-id symlink')
    parser.add_argument('--baud', type=int, default=19200, choices=[300,1200,4800,9600,19200])
    parser.add_argument('--port', type=int, default=4532, help='Unprivileged IPv4-loopback port, default 4532')
    parser.add_argument('--allow-hardware', action='store_true',
                        help='After validation, open the selected radio backend in the foreground')
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('--port must be an unprivileged TCP port')
    if os.geteuid() == 0:
        raise Refusal('Run as the intended ordinary station account, without sudo')
    receipt, binaries = verified_runtime(args.runtime_receipt)
    selected = static_profile(binaries)
    device = serial_metadata(args.serial_by_id)
    argv = [str(binaries['rigctld']), '-m', MODEL, '-r', str(args.serial_by_id),
            '-s', str(args.baud), '-T', LISTEN, '-t', str(args.port),
            '-C', CONFIG, '-P', 'NONE', '-D', 'NONE', '-vvvv']
    profile = {'hamlib_version':VERSION, 'model':MODEL, 'selected_configuration':selected,
               'static_ptt_capability':'None', 'serial_metadata':device,
               'listen_address':LISTEN, 'port':args.port, 'foreground_argv':argv,
               'runtime_receipt':str(args.runtime_receipt.resolve()),
               'source_commit':receipt.get('source_commit'),
               'hardware_launch_requested':args.allow_hardware,
               'physical_transmit_inhibit_verified':False,
               'limits':['Software profile only; no independent physical transmit interlock is established.',
                         'Hamlib TCP supports controls; clients must retain the receive-only command policy.']}
    if not args.allow_hardware:
        profile['serial_open_attempted'] = False
        profile['port_check'] = 'Deferred until explicit hardware launch; no listener is created.'
        print(json.dumps(profile, indent=2))
        return 0
    check_port_free(args.port)
    print(json.dumps(profile, indent=2), file=sys.stderr, flush=True)
    os.execv(str(binaries['rigctld']), argv)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (Refusal, OSError, ValueError, subprocess.SubprocessError) as error:
        print('Refused: '+str(error), file=sys.stderr)
        sys.exit(2)
