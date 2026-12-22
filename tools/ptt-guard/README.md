# Independent PTT guard for the IC-7200

**Engineering prototype. No physical qualification has been completed.**
Keep the station in receive. This directory contains a firmware reference
and offline tests. A manual antenna switch selects a load. It supplies
neither an automatic inhibit nor independently observed RF release.

The optional Linux backend in
[guarded.rs](../../rust/src/radio/guarded.rs) uses this controller as the
only keying route. The controller and host have separate clocks. The
controller owns PTT and a second fail-off transmit enable. The Linux
[system watchdog](https://docs.kernel.org/watchdog/watchdog-api.html)
can reset a computer. This experiment needs an independent means to
stop the transmitter itself. The [ATmega328P data sheet](https://www.microchip.com/content/dam/mchp/documents/MCU08/ProductDocuments/DataSheets/Atmel-7810-Automotive-Microcontrollers-ATmega328P_Datasheet.pdf)
describes the separate watchdog oscillator and reset behavior in section 10.8.

## Reproduce the offline tests

Use Linux, the project Rust toolchain, Cargo, a native C++11 compiler,
and optionally AVR GCC with avr-libc and binutils-avr. The firmware
target assumes a 16 MHz ATmega328P. From the repository root, run

```sh
out=$(mktemp -d) || exit 1
g++ -std=c++11 -Wall -Wextra -Werror tools/ptt-guard/test.cpp -o "$out/test"
"$out/test"
avr-g++ -mmcu=atmega328p -std=c++11 -Os -Wall -Wextra -Werror \
    tools/ptt-guard/controller.cpp -o "$out/guard.elf"
avr-size "$out/guard.elf"
cargo test --locked --manifest-path rust/Cargo.toml --features guarded-ptt --lib
cargo build --locked --manifest-path rust/Cargo.toml --features guarded-ptt --bin linkwise
```

The first test exercises the production timing logic on synthetic inputs.
The AVR build produces an ELF for engineering review. Neither command
flashes hardware. The Rust tests use a scripted transport and virtual
time. They never play the modem waveform or touch station hardware.
Passing builds or tests cannot prove that an installed controller cuts
power or that its sensors are calibrated.

## Required independent circuits

This is a logic interface specification. Electrical design, isolation,
contact ratings, detector calibration and fault coverage need a qualified
bench review. Do not connect MCU pins directly to a transmitter, RF
line, relay coil or supply. Use independently powered protection and
observation that remain operational after a host or radio power loss.

| ATmega port | Meaning at the isolated logic interface |
| --- | --- |
| PD0, PD1 | Dedicated UART RX and TX, 38,400 baud, 8N1 |
| PD2 | High only with a healthy supervised safety chain |
| PD3 | Local arm, low for reset and high while armed |
| PD4, PD5 | Complementary independent PTT released and asserted feedback |
| PD6, PD7 | Complementary independent RF quiet and RF present feedback |
| PB0 | High requests PTT through the isolated keying interface |
| PB1 | High requests independent transmit enable |

Both output paths must physically revert to inhibit on reset, high
impedance, broken wiring or loss of guard power. No bootloader may
pulse them. The enable path must inhibit **every** transmit route,
including stuck CAT, local controls, accessories and VOX. Arrange a
hardwired emergency stop, independent excess-power and reflected-power
trip, detector health supervision and fail-off bias outside firmware.
The chain must open the hardware gate directly on failure. PD2 reports
its health. Keep the detector and physical PTT feedback live through
release. PD4–PD7 are pairs of distinct indications. Equal levels in
either pair are invalid. A disconnected line must never simulate quiet.
An inverted copy of a single unsupervised reading does not meet this
requirement.

A detector threshold, envelope hold and noise margin require actual
measurements with the chosen frame. Quiet only means below that
qualified detection threshold. This interface does not measure watts,
decode RF or establish the absolute time of a sample.

## Timing and wire protocol

The controller starts inhibited. A quiet healthy reset with arm low
for at least 300 ms followed by a local arm transition opens a 30 s
opportunity. There is no remote arm or reset command. A stop, trip
or completed burst consumes the controller session. Recover locally
after inspecting the physical state. The firmware checks inputs each
loop with a 1 ms timer. The independent MCU reset watchdog is set to
a nominal 120 ms. Its tolerance and actual board behavior need testing.

The heartbeat limit is 200 ms. A separate 6,200 ms limit from assertion
cannot be extended. Loss of arm, inconsistent feedback, broken safety
chain, missing initial coincident RF and PTT within 650 ms, or subsequent
PTT loss or 250 ms RF dropout trips the guard. The host requests release
after one frame, even on a failed playback. Both output requests drop
before waiting for any confirmation. A successful report requires the
controller to observe released PTT and quiet RF continuously for 300 ms.
These are design settings. Physical operate and release times include
electrical, relay, clock and detector delays.

Each request is ten bytes. The first three bytes are ASCII LW followed
by version 1. Byte 3 is ASCII ? for status, K for one assertion, H for
heartbeat or S for unconditional release. Bytes 4–7 are a fresh host
nonce. Bytes 8–9 are the little-endian CRC-16 of bytes 0–7 with
polynomial 0x1021, initial value 0xffff, no reflection or final XOR.
A response uses LR, version 1, status, echoed nonce and recomputed CRC.
Status bits from least significant to most significant denote valid
inputs, armed, driving, PTT asserted, RF present, trip, stable quiet
and prior coincident RF and PTT. Only H refreshes the heartbeat.
The CRC and nonce detect accidental corruption and stale replies.
They provide no access control. Restrict both the port and station
account to the approved service. Keep the UART off all shared buses.

## Station boundary and MCP contract

The normal binaries, raw rigctld backend and simulation cannot assert
this route. A separate build with the `guarded-ptt` feature and backend
name `guarded` is required. Do not install a profile until the physical
acceptance criteria below have passed. The commissioning authority
must control the binary, service environment, device mapping, evidence
and policy files. Any user able to control the UART, hardware wiring,
rigctld service or executable independently is outside this trust model.

The guarded backend reads one root-owned regular file at
`/etc/linkwise/guarded-ptt.json` in a protected directory. It rejects
a final symlink, group or other writes, unknown fields, blank approval
identifiers and out-of-window operations. The JSON keys are

| Field | Meaning |
| --- | --- |
| controller | Dedicated tty under /dev/serial/by-id/ with prefix usb-Linkwise_RF_Guard_ assigned to the qualified controller |
| frame_id | H and eight hexadecimal characters, fresh for one session |
| from_ms, until_ms | UTC epoch milliseconds for a 10–60 second local authorization |
| max_power_fraction | Maximum permitted normalized CAT reading above zero through one |
| audio_scale | Previously calibrated linear PCM scale above zero through one |
| qualification_id | Reference to the installation and conducted qualification |
| authorization_id | Reference to the local single-window operating approval |

The two IDs are audit references. The service relies on the local
authority to validate them and provide fresh channel clearance,
eligibility, permitted power, station identification and RF monitoring.
Never use CAT fractions as wattmeter readings. A 30 W value from a
prior conversation has no effect on the guard. The frame alone does
not identify the station. No automatic CW identification is included.

The backend requires exclusive local rigctld on 127.0.0.1 port 4532
and rejects OLM or radio-write configuration. It verifies USB on
7.098500 MHz, split off, zero XIT, normalized RF power and independent
PTT/RF feedback. The guard uses its PTT sensor when CAT PTT is unknown.
The transmitter must remain on the approved channel. Repeated CAT
checks run during playback. Unsupported required fields cause a hold.
The guard synthesizes one 5.376 s level-1 BW500 frame, control 153,
and uses /usr/bin/aplay with the dedicated ALSA CODEC device. Validate
that mapping, the 48 kHz mono S16_LE path, USB modulation source,
headroom, isolation and absence of other keying routes before use.

The existing [MCP tools](../../rust/docs/mcp-usage.md) have the following
semantics on this route.

1. `link_get_ptt_session` reports the physical session and current
   controller feedback. A session report alone never grants a burst.
2. `link_request_ptt_permit` requires that session ID and revision.
   It checks readiness and writes an exclusive durable lockout at
   `/var/lib/linkwise/ptt.lockout` before issuing one permit valid for
   at most three seconds. Use a private persistent state directory.
   A restart cannot discard the lockout. Local recovery requires
   independent confirmation, review and a new authorization.
3. `radio_ptt_request` with key_up consumes the permit, rechecks
   conditions, requests PTT and waits for physical PTT before playing.
   The host sends heartbeats and expects rapid RF onset. A completed
   request returns the final released state with RF evidence. A positive
   release result alone says nothing about frame delivery.
4. The same tool with key_down needs no permit. It requests immediate
   stop before audit I/O, even during playback. A missing confirmation,
   timeout or audit failure requires local intervention. Never retry
   key-up to investigate an uncertain outcome.

## Commissioning still required

Follow the [inhibited station worksheet](../ic7200-qualification/bench.md)
and [issue 49](https://github.com/8r4n/linkwise/issues/49). First exercise
logic and isolated contact outputs under positive hardware inhibition.
Test stuck inputs, loss of arm, host death, firmware stall, UART loss,
audio and CAT failures, every alternative keying route, independent
emergency stop and restart with a pending incident. Demonstrate that
both outputs fail off, the detector notices a stuck transmitter and no
software restart restores eligibility. Measure worst-case delays against
agreed limits before accepting this profile.

Then follow [issue 59](https://github.com/8r4n/linkwise/issues/59)
on a separately authorized, instrumented conducted setup. Capture the
local monitor waveform with independent UTC uncertainty, actual forward
and reflected power, frame identity, onset and verified release. Keep
the first field visit blocked pending this evidence and the separate
[UCSD timing qualification](https://github.com/8r4n/linkwise/issues/180).
