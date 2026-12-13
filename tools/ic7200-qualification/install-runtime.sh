#!/usr/bin/env bash
# Build a pinned native Ubuntu ARM64 receive-qualification software candidate.
# Usage/prerequisites/limits: ../../docs/runtime-build.md
# No sudo, service activation, radio/serial open, audio open, PTT or RF action.
set -euo pipefail
exec python3 - "$@" <<'PY'
import argparse, datetime, hashlib, json, os, pathlib, platform
import shutil, subprocess, sys, tarfile, urllib.request

COMMIT = 'f72f39f2c6b1967efadaed74935472d019b4b66e'
RUST = '1.100.1'
RUSTUP = '1.29.3'
HAMLIB = '4.7.2'
STATIC_RECEIVE_CONF = ('ptt_type=None,dcd_type=None,auto_power_on=0,auto_power_off=0,'
                       'rts_state=OFF,dtr_state=OFF,poll_interval=0,cache_timeout=0')
DOWNLOADS = {
    'rustup-init': (
        'https://static.rust-lang.org/rustup/archive/1.29.3/aarch64-unknown-linux-gnu/rustup-init',
        '9f608c142e0e38a78957d0661ba1dfaf0b6fb37184cfaa4b9a0aa57af6184282'),
    'hamlib-4.7.2.tar.gz': (
        'https://github.com/Hamlib/Hamlib/releases/download/4.7.2/hamlib-4.7.2.tar.gz',
        'ae1fcf2dbc80ea0786ea8f047b09399c3f7737d1930442f61a031708ed33e88f'),
}

parser = argparse.ArgumentParser(description='Build pinned user-space qualification software; never opens radio/audio devices.')
parser.add_argument('--prefix', type=pathlib.Path, help='Isolated artifact prefix; default is a new timestamped directory on the home SSD')
parser.add_argument('--jobs', type=int, default=4, help='Parallel compiler jobs, default 4')
parser.add_argument('--download-only', action='store_true', help='Verify/download official artifacts without installing or building')
args = parser.parse_args()
if platform.system() != 'Linux' or platform.machine() != 'aarch64':
    parser.error('Run natively on Linux aarch64.')
if os.geteuid() == 0:
    parser.error('Run as the ordinary qualification user, without sudo.')
if not 1 <= args.jobs <= 16:
    parser.error('--jobs must be between 1 and 16')
os.umask(0o077)
stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
prefix = (args.prefix or pathlib.Path.home()/'.local/share/linkwise-qualification/issue48'/('native-'+stamp)).expanduser().resolve()
prefix.mkdir(parents=True, exist_ok=True, mode=0o700)
run_dir = prefix/'runs'/stamp
run_dir.mkdir(parents=True, mode=0o700)
downloads = prefix/'downloads'
downloads.mkdir(exist_ok=True)
receipt = {'started_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
           'prefix':str(prefix), 'source_commit':COMMIT, 'rust_toolchain':RUST,
           'rustup_version':RUSTUP, 'hamlib_version':HAMLIB,
           'host':platform.node(), 'kernel':platform.release(),
           'architecture':platform.machine(), 'steps':[], 'downloads':[],
           'qualification_scope':'Native Ubuntu ARM64 source candidate; not production Rocky certification',
           'radio_or_serial_open_attempted':False, 'audio_device_open_attempted':False,
           'service_activation_attempted':False}
receipt_path = run_dir/'receipt.json'

def save():
    receipt_path.write_text(json.dumps(receipt,indent=2)+'\n')

def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda:source.read(1024*1024), b''):
            result.update(chunk)
    return result.hexdigest()

env = dict(os.environ, RUSTUP_HOME=str(prefix/'rustup'), CARGO_HOME=str(prefix/'cargo'),
           RUSTUP_TOOLCHAIN=RUST, CARGO_TARGET_DIR=str(prefix/'build/linkwise'),
           CARGO_BUILD_JOBS=str(args.jobs), GIT_TERMINAL_PROMPT='0')
env['PATH'] = str(prefix/'cargo/bin')+':'+env['PATH']

def run(name, command, cwd=None):
    log_path = run_dir/(name+'.log')
    with log_path.open('w') as log:
        result = subprocess.run(command,cwd=str(cwd or prefix),env=env,
                                stdout=log,stderr=subprocess.STDOUT)
    step = {'stage':name,'command':command,'exit_code':result.returncode,'log':str(log_path)}
    receipt['steps'].append(step)
    save()
    print(json.dumps(step),flush=True)
    if result.returncode:
        raise RuntimeError(name+' failed; inspect its recorded log')

try:
    for name,(url,expected) in DOWNLOADS.items():
        target = downloads/name
        if not target.exists():
            partial = downloads/(name+'.partial')
            with urllib.request.urlopen(url,timeout=45) as source, partial.open('xb') as out:
                shutil.copyfileobj(source,out)
            if digest(partial) != expected:
                raise RuntimeError('Downloaded artifact digest mismatch: '+name)
            partial.rename(target)
        if digest(target) != expected:
            raise RuntimeError('Existing artifact digest mismatch: '+name)
        receipt['downloads'].append({'name':name,'url':url,'sha256':expected,'bytes':target.stat().st_size})
        save()
    if args.download_only:
        receipt['result'] = 'downloads_verified_only'
        save()
        print(receipt_path)
        sys.exit(0)
    for command in ['git','gcc','g++','make','pkg-config','tar','ldd']:
        if not shutil.which(command):
            raise RuntimeError('Missing build prerequisite: '+command)
    run('alsa-development-check',['pkg-config','--modversion','alsa'])
    receipt['glibc'] = subprocess.check_output(['getconf','GNU_LIBC_VERSION'],text=True).strip()
    receipt['os_release'] = pathlib.Path('/etc/os-release').read_text()
    cargo = prefix/'cargo/bin/cargo'
    if not cargo.exists():
        installer = downloads/'rustup-init'
        installer.chmod(0o700)
        run('rustup-install',[str(installer),'-y','--no-modify-path','--profile','minimal',
                             '--default-host','aarch64-unknown-linux-gnu','--default-toolchain',RUST])
    run('rustc-version',[str(prefix/'cargo/bin/rustc'),'+'+RUST,'--version','--verbose'])
    run('cargo-version',[str(cargo),'+'+RUST,'--version'])
    source_root = prefix/'source'
    source_root.mkdir(exist_ok=True)
    hamlib_source = source_root/('hamlib-'+HAMLIB)
    if not hamlib_source.exists():
        # The official archive is SHA256-verified above. Preserve source files.
        with tarfile.open(str(downloads/('hamlib-'+HAMLIB+'.tar.gz'))) as archive:
            for member in archive.getmembers():
                dest = (source_root/member.name).resolve()
                if source_root.resolve() not in dest.parents:
                    raise RuntimeError('Archive member escapes the isolated source directory')
            archive.extractall(str(source_root))
    hamlib_build = prefix/'build'/('hamlib-'+HAMLIB)
    hamlib_build.mkdir(parents=True,exist_ok=True)
    hamlib_install = prefix/('hamlib-'+HAMLIB)
    configure = [str(hamlib_source/'configure'),'--prefix='+str(hamlib_install),
                 '--disable-shared','--enable-static','--without-cxx-binding',
                 '--without-readline','--without-xml-support','--without-python-binding',
                 '--without-perl-binding','--without-tcl-binding','--without-lua-binding',
                 '--disable-html-matrix']
    run('hamlib-configure',configure,hamlib_build)
    run('hamlib-build',['make','-j'+str(args.jobs)],hamlib_build)
    run('hamlib-install',['make','install'],hamlib_build)
    run('hamlib-version',[str(hamlib_install/'bin/rigctl'),'--version'])
    run('hamlib-model-list',[str(hamlib_install/'bin/rigctl'),'-l'])
    # In the pinned rigctl source, -L prints config but DOES NOT exit alone.
    # For direct model 3061, adding -u exits after dumpcaps, before rig_open.
    # Never remove -u, use NETRIGCTL model 2, or supply a serial device here.
    run('hamlib-ic7200-config-and-caps',[str(hamlib_install/'bin/rigctl'),'-m','3061',
        '-C',STATIC_RECEIVE_CONF,'-P','NONE','-D','NONE','-L','-u'])
    source = source_root/'linkwise'
    if not source.exists():
        run('linkwise-clone',['git','-c','credential.helper=','clone','--filter=blob:none',
            '--no-checkout','--depth','1','--single-branch','--branch','main',
            'https://github.com/8r4n/linkwise.git',str(source)])
        run('linkwise-sparse',['git','-C',str(source),'config','core.sparseCheckout','true'])
        (source/'.git/info/sparse-checkout').write_text('/*\n!/*/\n/rust/\n')
        run('linkwise-pin-fetch',['git','-C',str(source),'fetch','--depth','1','origin',COMMIT])
        run('linkwise-pin-checkout',['git','-C',str(source),'checkout','--detach',COMMIT])
    actual = subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],text=True).strip()
    status = subprocess.check_output(['git','-C',str(source),'status','--porcelain'],text=True).strip()
    if actual != COMMIT or status:
        raise RuntimeError('Existing isolated Linkwise checkout has a different commit or local changes; preserve it and choose a new prefix')
    receipt['source_status'] = status
    receipt['cargo_lock_sha256'] = digest(source/'rust/Cargo.lock')
    pin = subprocess.check_output(['git','-C',str(source),'show','HEAD:containers/hamlib.lock'],text=True)
    if ('release = "'+HAMLIB+'"') not in pin or DOWNLOADS['hamlib-4.7.2.tar.gz'][1] not in pin:
        raise RuntimeError('Hamlib build constants do not match the frozen repository pin')
    run('linkwise-build',[str(cargo),'+'+RUST,'build','--locked','--release',
        '--manifest-path',str(source/'rust/Cargo.toml'),'--features','audio-device',
        '--bin','linkwise','--bin','linkwise-modemd'],source)
    binary_dir = prefix/'linkwise/bin'
    binary_dir.mkdir(parents=True,exist_ok=True)
    receipt['artifacts'] = []
    for name in ['linkwise','linkwise-modemd']:
        target = binary_dir/name
        shutil.copy2(prefix/'build/linkwise/release'/name,target)
        target.chmod(0o755)
        run(name+'-version',[str(target),'--version'])
        run(name+'-linkage',['ldd',str(target)])
        receipt['artifacts'].append({'name':name,'path':str(target),'sha256':digest(target),'bytes':target.stat().st_size})
    receipt['hamlib_prefix'] = str(hamlib_install)
    receipt['hamlib_artifacts'] = [{'name':name,'path':str(hamlib_install/'bin'/name),
                                  'sha256':digest(hamlib_install/'bin'/name),
                                  'bytes':(hamlib_install/'bin'/name).stat().st_size}
                                 for name in ['rigctl','rigctld']]
    receipt['features'] = ['audio-device']
    receipt['source_checkout'] = str(source)
    receipt['result'] = 'software_built_and_static_metadata_checked'
    save()
    print('Receipt: '+str(receipt_path))
except Exception as error:
    receipt['result'] = 'failed'
    receipt['error_type'] = type(error).__name__
    save()
    print('Runtime preparation failed: '+str(error)+'; receipt: '+str(receipt_path),file=sys.stderr)
    sys.exit(1)
PY
