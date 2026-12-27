# Linkwise modem setup

Choose how the station should run before connecting an application. The
same command port has two different uses. A receive-only station reports
status. A two-way station accepts modem commands and uses a second socket
for binary DATA.

| Goal | Operation | Devices and connections |
| --- | --- | --- |
| Test the software without hardware | `linkwise-modemd --simulate` | Simulated exchange only |
| Check a station file | `linkwise-modemd --check-config station.json` | Reads JSON and any referenced profile |
| Check devices and ports | `linkwise-modemd --check-station station.json` | Opens capture, checks output format and briefly binds both host ports |
| Count received frames | `linkwise-modemd --serve-station station.json` without `bandwidth` | Capture and one loopback JSON socket |
| Run a two-way station | The same command with `bandwidth` set in the file | Half-duplex audio and two loopback host sockets |
| Test two software modems | `--serve-virtual-bw500` or `--serve-virtual-wide` | A host pair and a separate waveform cable per modem |

## Check your build

On Windows, the program is `linkwise-modemd.exe`. Run these commands from
a terminal with the program on your search path.

```text
linkwise-modemd --version
linkwise-modemd --host-capabilities
linkwise-modemd --simulate
```

The capabilities JSON reports the host dialects supported by this build.
Check `native_audio_build` before using audio hardware. If it is false,
use an audio-enabled package or build from the repository root with
`cargo build --locked --manifest-path rust/Cargo.toml --features audio-device --bin linkwise-modemd`.
The simulations and socket-only waveform tests also run without audio
support. The simulation checks 256 binary bytes and recovery of a lost
answer. It does not exercise an audio device.

## Create a receive-only station

1. Start with an isolated audio route. Disable VOX and keep automatic
   transmit controls inactive while selecting devices.
2. Run `linkwise-modemd --audio-devices`. If several names look alike,
   compare the input and output lists before and after connecting the
   interface.
3. Save the following as `station.json`. Replace the callsign and both
   device names. Copy the complete name from each list. Channel `0` is
   the first channel.

```json
{
  "version": 1,
  "callsign": "W1AW",
  "input":  { "name": "Your input device", "channel": 0 },
  "output": { "name": "Your output device", "channel": 0 }
}
```

Use UTF-8 JSON up to 16 KiB. Both device objects are required even when
the station only captures audio. Use one to six ASCII letters or digits
for the base callsign. An optional SSID runs from `-1` through `-15`
without leading zeros. The loader trims surrounding callsign whitespace
and uppercases letters. Unknown fields are rejected.

The command and DATA ports default to `8300` and `8301` on `127.0.0.1`.
Use `command_port` and `data_port` to change them. Choose distinct integer
ports from 1 through 65535. Ordinary local sockets accept unauthenticated
connections. Use a trusted computer and keep those ports on loopback.

## Validate the file and audio route

Run these checks from the directory containing `station.json`. Stop any
other instance using the same devices or ports first.

```text
linkwise-modemd --check-config station.json
linkwise-modemd --check-station station.json
```

The first command validates the file and any referenced waveform profile.
The second waits up to two seconds for a capture block, checks support for
48 kHz playback on the named channel and tries to reserve **both** host
ports, even for diagnostics. It releases the ports when it exits. Silent
samples can pass. The check plays no audio and cannot verify routing,
signal quality, push-to-talk (PTT) or two-way delivery.

## Read receive status

With `bandwidth` omitted, start the foreground station.

```text
linkwise-modemd --serve-station station.json
```

In another terminal, read one JSON snapshot. On systems with netcat use
`nc 127.0.0.1 8300`. With Python 3 the equivalent is

```sh
python3 -c "import socket; s=socket.create_connection(('127.0.0.1',8300),3); print(s.makefile().readline().strip()); s.close()"
```

A healthy capture stream before the first decode can look like this.

```json
{"ready":true,"received_frames":0,"last_level":null}
```

Each connection returns one line and closes. `ready` reports capture
availability. `received_frames` counts frames since startup and
`last_level` holds the most recent decoded level. The counters provide
no message bodies or audio stream. Diagnostics leave the DATA port free.
If capture fails, the station retries with delays from one to 30 seconds.
Check the error log when `ready` remains false.

The diagnostic receiver scans for BW500 level 1–3 pilots and level 7
OFDM. For measured level-4 decoding add `bw500_profile`. Obtain the
profile from a trusted copy or run `python3 tools/fetch-modem-profile.py`
from the repository root. The helper prints the path and needs network
access on first use. Copy the file beside `station.json` or give its
absolute path. Relative paths start at the station file’s directory.
The profile may be at most 128 KiB.

## Run the two-way modem

**A two-way station can produce transmit audio.** A client may initiate
a call or enable automatic answers. Start on isolated capture and playback
devices. Linkwise leaves frequency selection and PTT control to external
equipment. Confirm the selected route independently before using it with
a radio.

This example uses a BW500 profile alongside the station file. Replace
the callsign and device names.

```json
{
  "version": 1,
  "callsign": "W1AW",
  "input":  { "name": "Virtual input", "channel": 0 },
  "output": { "name": "Virtual output", "channel": 0 },
  "bandwidth": 500,
  "bw500_profile": "bw500-level4.json",
  "host_profile": "linkwise-v1",
  "command_port": 8300,
  "data_port": 8301
}
```

- Choose `500` for BW500. This mode requires `bw500_profile`.
- Choose `2300` or `2750` for a built-in wide waveform and remove
  `bw500_profile`. Both ends must use compatible widths.
- Keep `host_profile` at its default `linkwise-v1` for ordinary use.
  Experimental `varac-v1` requires explicit BW500. It requires a matching
  `MYCALL` before `CONNECT`, `LISTEN ON` or `CHAT ON`. Both ON commands
  enable automatic answering. The profile lacks a live KISS endpoint
  and `LISTEN CQ`. Full stock VarAC interoperability remains unverified.

Repeat both checks, then run `linkwise-modemd --serve-station station.json`
or start one installed service. Allow one local application to attach
both the command and DATA sockets. For a Winlink Express peer-to-peer
test, select VARA HF P2P, disable VARA auto-launch, use `127.0.0.1` and
the configured command port, and match the station bandwidth. Choose
the next consecutive port for DATA. Gateway sessions are unsupported.

To close cleanly, use the application’s disconnect action and wait for
`DISCONNECTED` before stopping the daemon. A forced stop can interrupt
playback. Stop a foreground station with Ctrl-C. Restart after editing
the file. For native sessions owned by a supervisor, see the
[managed-session guide](modem-runtime.md#run-one-managed-native-session).

## Installed services

| Platform | Station file | Operation |
| --- | --- | --- |
| Linux per-user service | `~/.config/linkwise/station.json` | `systemctl --user start linkwise-modem.service` |
| Linux system service | `/etc/linkwise/station.json` | Use receive diagnostics only pending [issue #166](https://github.com/8r4n/linkwise/issues/166) |
| macOS login agent | `~/Library/Application Support/Linkwise/station.json` | Use the installed login agent instructions |
| Windows service | `%ProgramData%\Linkwise\station.json` | Start `LinkwiseModem` from Services |

Native two-way processes need write access to `$HOME/.linkwise/audio-leases`
on Unix or `%LOCALAPPDATA%\.linkwise\audio-leases` on Windows. The Linux
system unit uses `HOME=/run/linkwise-modem` for private runtime locks.
If your installed unit still uses `HOME=/nonexistent`, use a per-user
service or foreground process with a writable home for two-way audio.
Passing
`--check-station` does not test the device locks. Locks apply to device
names within one lock directory. Avoid running multiple station accounts
against the same hardware.

### Windows test settings

Only the installed Windows service interprets `winlink_test_audio_port`
as a request for a BW500 waveform test socket. In that mode omit
`bandwidth`, supply `bw500_profile`, use consecutive host ports and
choose a distinct nonzero third port. Attach the waveform peer before
opening the application. A foreground launch without `bandwidth`
continues to use receive diagnostics. The station check leaves the third
port untested.

In Windows receive diagnostics, `"verify_bw500_fixture": true` adds
`exact_fixture_matches` to the status. It counts level-2 frames with
control byte `0x99` and payload bytes 0 through 21 in order. Remove the
switch after an isolated capture test. Other platforms reject these
Windows-only fields.

## Start an isolated wide-mode bench

Run one process per test station. Use separate port triples when both
stations run on the same host. Choose the same width for both ends.

```text
linkwise-modemd --serve-virtual-wide W1AW 2300 8300 8301 8302
```

Attach a waveform relay to the audio port first. A program using a virtual
audio route can instead attach the optional bridge from another terminal.

```text
linkwise-modemd --virtual-audio-device 8302 "Virtual input" "Virtual output"
```

The bridge captures and plays on channel zero. Use dedicated virtual
devices with independent paths. A single station has no automatic peer.
See the [runtime guide](modem-runtime.md#serve-a-wide-mode-bench-session)
for limits and two-station regression commands.

## Troubleshooting

| What you see | What to check |
| --- | --- |
| Missing audio support | Check `native_audio_build` with `--host-capabilities`. |
| Unknown field or invalid profile | Check spelling, platform, JSON types, mode and the profile path relative to the station file. |
| Capture does not start | Check microphone permission for the launching account, exact names, channel number and 48 kHz support. |
| Ports unavailable | Stop a competing instance or choose a free pair. Diagnostics still validate both port numbers. |
| JSON instead of a modem reply | The station is in receive diagnostics. Check which file and service the client is using. |
| Native device lock error | Check the service account’s home directory and other processes using either named device. Leave the lock files in place. |
| Playback interruption fault | Check the isolated audio and external PTT route, stop the station and restart it after resolving the fault. |

Record `linkwise-modemd --version`, `--host-capabilities` and the failing
check when reporting a problem. Exclude private supervisor tokens and
station credentials.
