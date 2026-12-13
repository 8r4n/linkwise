# Native Xavier receive-qualification runtime

`tools/ic7200-qualification/install-runtime.sh` prepares a **native Ubuntu
20.04 ARM64 qualification candidate**. It does not establish production Rocky
certification, radio operation, occupancy accuracy, or transmit safety.

Run as `agent` on Xavier, without `sudo`:

```sh
bash tools/ic7200-qualification/install-runtime.sh --download-only
bash tools/ic7200-qualification/install-runtime.sh --prefix /home/agent/.local/share/linkwise-qualification/issue48/my-new-build
```

The default prefix is a new timestamped directory under
`~/.local/share/linkwise-qualification/issue48/`, on the home SSD. Specify the
same `--prefix` to reuse verified downloads and resume a failed build. Existing
unverified/partial downloads or changed source checkouts are preserved and cause
a failure; inspect them or select a new prefix. Each invocation saves a separate
timestamped receipt and logs under `<prefix>/runs/`. `--jobs 4` is the default.

## Prerequisites

Use Linux `aarch64`, Python 3.8+, Git, GCC, G++, make, libc development headers,
pkg-config, ALSA development headers, tar, xz, and outbound HTTPS access to
official Rust distribution servers, GitHub and crates.io. On this Ubuntu host,
the administrator supplied `build-essential`, `automake` and `libltdl-dev`;
`libasound2-dev`, `pkg-config` and `libusb-1.0-0-dev` were already installed.
The script itself never invokes APT or sudo. Missing prerequisites are reported.

Ubuntu's cached Rust/Cargo 1.75 candidates are too old for the crate's Rust 1.88
minimum and 2024 edition. The script installs official Rust **1.100.1** through
pinned native rustup **1.29.3**, with the minimal profile and only the native
host. Both Rust homes are isolated below the prefix; existing user toolchains,
PATH startup files and services are preserved. Explicit `cargo +1.100.1`
avoids the repository's development toolchain file requesting six targets.

## Frozen inputs and outputs

- Linkwise source: `8r4n/linkwise` commit
  `f72f39f2c6b1967efadaed74935472d019b4b66e`, checked out detached in a new
  sparse source tree. The existing field-work checkout is not changed.
- Hamlib: **4.7.2**, matching `containers/hamlib.lock` at that commit. The
  official release source SHA-256 is
  `ae1fcf2dbc80ea0786ea8f047b09399c3f7737d1930442f61a031708ed33e88f`.
- Native rustup-init SHA-256:
  `9f608c142e0e38a78957d0661ba1dfaf0b6fb37184cfaa4b9a0aa57af6184282`.
  Rustup also verifies component downloads through its official distribution
  metadata. The source hashes identify the exact received inputs; no separate
  release-signature validation is claimed.

Hamlib is built with its library linked statically into its utilities, without
language bindings, readline or XML support. Other system libraries can remain
dynamic. It installs into `<prefix>/hamlib-4.7.2/`; it does not replace the OS
Hamlib or alter `LD_LIBRARY_PATH` globally. Linkwise uses its original Cargo
lockfile and the `audio-device` feature, and installs its two binaries only into
`<prefix>/linkwise/bin/`. No TLS/secure-transfer qualification is implied.

Receipts retain command lines, exit codes, log paths, native host/kernel/glibc,
source commit, features and binary hashes. Native compilation on glibc 2.31
avoids assuming that binaries built on Ubuntu 24.04 can run on this older host.

## Device boundary

The script runs software version checks and Hamlib model/configuration/
capability dumps only. For Hamlib 4.x the IC-7200 model is **3061**; model 3073
is the IC-7300. It uses only `rigctl -l` and the combined
`rigctl -m 3061 -L -u`, with the following combined in-memory configuration and
redundant `-P NONE -D NONE` options:

```text
ptt_type=None,dcd_type=None,auto_power_on=0,auto_power_off=0,rts_state=OFF,dtr_state=OFF,poll_interval=0,cache_timeout=0
```

The generic configuration keys set the actual PTT/DCD ports to `None` in this
Hamlib release; `-P NONE -D NONE` alone do not reliably override the backend's
existing port types. Configuration is one combined string, not the standalone
`-C auto_power_on=0` special case. These options are statically listed only.

In the pinned source, `-u` exits after capabilities for
this direct backend, before `rig_open`. **Do not run `-L` alone:** it prints
configuration and then continues into opening the backend. NETRIGCTL model 2
has a different capability-dump path and is not used by this script.

No serial device is supplied or opened, no CAT is sent, no audio device is
opened, and no service, PTT, tuning or transmission is started. No credentials,
private keys or Wi-Fi secrets are read. The candidate is ready only for a
separately reviewed hardware test. Firmware remains unknown until actual
evidence supplies it; a hardware transmit inhibit must not be inferred from
software defaults.

Official provenance:

- [Frozen Hamlib pin](https://github.com/8r4n/linkwise/blob/f72f39f2c6b1967efadaed74935472d019b4b66e/containers/hamlib.lock)
- [Hamlib 4.7.2 release](https://github.com/Hamlib/Hamlib/releases/tag/4.7.2)
- [Rust stable manifest](https://static.rust-lang.org/dist/channel-rust-stable.toml)
- [Versioned rustup distribution](https://static.rust-lang.org/rustup/archive/1.29.3/aarch64-unknown-linux-gnu/rustup-init.sha256)

## First native build evidence

On 13 December 2026, the frozen source built successfully on Xavier's Ubuntu
20.04 / glibc 2.31 host with Rust/Cargo 1.100.1. Both installed Linkwise
executables report 0.1.0. The repository-pinned Hamlib reports
`4.7.2 2026-06-21T13:07:37Z SHA=40f63488f`.

The software checks passed: both Linkwise version/linkage checks, both Hamlib
version/linkage checks, the model list and the combined static IC-7200
configuration/capability dump. That dump reports `ptt_type` and `dcd_type`
selected values `None`, RTS/DTR `OFF`, auto-power on/off `0`, and polling/cache
`0`. Its capability summary says PTT `None` but DCD `Rig capable`; the latter
describes backend capability and must not be presented as a hardware observation.

The artifact prefix is
`/home/agent/.local/share/linkwise-qualification/issue48/native-20261213230342Z`.
Its `runtime-candidate-receipt.json` contains all four installed binary hashes;
`evidence/` retains the static outputs and build receipts. On the Mac, the
copied evidence is under
`outputs/site-check-2026-12-13/runtime-candidate/`. A provisional 4.6.2 compile
was stopped before installation when the repository's 4.7.2 pin was confirmed;
its source and build logs remain separate history and are not selected.

The native builds used the documented commands with separate build logs. The
reusable installer passed Bash/Python syntax, help, and native `--download-only`
verification against the existing official artifacts. A second complete fresh
installation through that combined wrapper has not been performed. No serial
or audio device was opened and no station service was activated by these checks.

## Guarded foreground receive backend

Use `tools/ic7200-qualification/start-readonly-backend.py` as the ordinary
station account to avoid constructing Hamlib's receive configuration by hand.
It requires a trusted runtime receipt and the actual IC-7200 stable serial path.
The default validates software hashes, version and the static selected profile,
checks the serial node's kernel TTY identity and account permissions, then prints
JSON. It does **not** open the serial port or start a backend:

```sh
python3 tools/ic7200-qualification/start-readonly-backend.py \
  --runtime-receipt /path/to/runtime-candidate-receipt.json \
  --serial-by-id /dev/serial/by-id/ACTUAL_IC_7200_DEVICE
```

Only add `--allow-hardware` when intentionally starting this foreground backend.
The launcher first checks that IPv4 loopback port 4532 is free; it refuses to
start a second backend there. `--baud` defaults to 19200, and `--port` can select
an unprivileged port. The listen address is fixed to `127.0.0.1`; arbitrary
configuration, PTT, DCD, auto-power and listen-address overrides are not accepted.
Confirm one backend owns the device, including when using a different port.
The port preflight closes before execution and is not an atomic reservation.

The only hardware command executed is foreground `rigctld` with model 3061,
the selected serial path, baud/loopback port, and the fixed combined configuration
shown above. It replaces the launcher process; there is no background process
or service registration. Standard output and error are inherited. Redirect them
to a private log if needed. Ctrl-C stops that foreground process.

The launcher first verifies both Hamlib binary hashes against the trusted receipt
and requires version 4.7.2 plus the pinned source archive hash. Its static
`rigctl -L -u` query must confirm every selected safe value and PTT capability
`None`; missing, duplicate or unsafe values are rejected. The DCD capability
label can remain `Rig capable` while the selected `dcd_type` is `None`.

This profile suppresses PTT routes and automatic power/serial-line actions. It
does not turn Hamlib's TCP protocol into a command allowlist: use only the scoped
receive client, with Linkwise's `LINKWISE_RADIO_WRITES=false` and no enabled
write controls. It does not establish an independent physical transmit interlock
or measured RF power. PTT readback can be unsupported with PTT disabled; record
that as unknown rather than claiming that software confirmed the radio unkeyed.
The launcher does not invoke a model, tune, play audio, or operate the tuner.

Offline validation, without a radio:

```sh
python3 tools/ic7200-qualification/test_readonly_launcher.py
```

The tests verify rejection of a changed binary before execution, rejection of
an unsafe PTT default or missing DCD selection, and correct treatment of the
capability-versus-selected-DCD distinction.
All four tests passed. The launcher's default mode also passed on Xavier's
Python 3.8.10 against the actual candidate receipt and registered IC-7200 TTY,
without opening serial or changing the already running backend. Subsequently,
the explicit hardware path started the temporary backend for the recorded
process-disconnect recovery trial. Fresh partial readbacks recovered, and the
backend was stopped after the final observations. See the
[dated characterization](testing/ic7200-receive-qualification.md); this does
not establish a physical transmit interlock.
