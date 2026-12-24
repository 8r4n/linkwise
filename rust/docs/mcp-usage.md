# Using the Linkwise radio MCP server

Run `linkwise` without arguments to serve MCP over standard input and
output. The default is a simulated radio. **Only the optional Linux
attended backend can key a physical transmitter through MCP.** The
operator arms one attempt outside MCP. Keep the station in simulation
for client development.

## Choose a radio backend

Set `LINKWISE_RADIO_BACKEND` before launching the process. Use
`tools/list` to discover request schemas. A listed tool can still
return `unsupported` or `denied` on the selected route.

| Backend | Radio state and controls | Telemetry tools | PTT |
| --- | --- | --- | --- |
| `simulated` (default) | In-memory frequency, mode and RF power | No hardware snapshots | Key-up denied |
| [`simulated-bench`](#simulated-bench-ptt) | Fixed virtual radio, settings locked | No hardware snapshots | One simulated permit and burst per process |
| [`rigctld`](#receive-only-readback) | Hamlib catalog, readback and policy-limited CAT writes | RX snapshot from advertised controls | Physical key-up denied, release can request RX |
| [`attended`](#attended-ic-7200) | IC-7200 supervisor, no generic setting writes | Cached TX, audio and RX snapshots | One locally armed physical attempt |

The [station profile](#station-inventory-and-shadow-operation) adds
inventory and ranking. Shadow sessions use the ordinary simulator.
Both one-shot backends reject `LINKWISE_OLM_CONFIG`. A shadow grant,
a bench permit and an attended permit belong to different sessions.
`link_abort_session` addresses a shadow attempt. It cannot release the
IC-7200. See [PTT and recovery](#ptt-and-recovery) for the attended route.

## Read a loopback report

Use a current source build for this separate mode. The pinned simulator
example below predates it. First run the [virtual ALSA collector](../../tools/attended-ptt/LOOPBACK.md)
and keep its report path. Configure your MCP client to start the binary
with these arguments, substituting your own absolute paths.

```sh
/path/to/linkwise audio-loopback /private/path/watched.json
```

After initialization, `tools/list` exposes just one read-only tool.
The server never constructs a radio backend and ignores station and
transmit configuration. Send these `tools/call` parameters.

```json
{"name": "radio_get_loopback_telemetry", "arguments": {}}
```

Each call reads the configured file again. A missing, oversized,
unrecognized or future-dated report returns `unavailable`. Supply a
regular file under 32 KiB in a trusted directory. The server checks
the report format and does not authenticate the producer.

* `data.age_ms` measures time since the collector published its snapshot.
  The MCP envelope timestamp describes the read. Check
  `data.report.complete` before treating the mixer watch as finished.
* `data.digital_pass` summarizes only the five virtual trials. Inspect
  `data.report.trials` for sample counts, errors, levels and decodes.
* `data.report.mixer` contains the optional watch. Check `missing`,
  `gain_changes`, `mute_changes`, `events` and `latest` separately.
  The last reading may be historical. A closed playback endpoint
  provides no evidence of radio PTT state.

## Simulated radio MCP quickstart

Use this read-only example to discover tools and inspect the initial state over
[MCP stdio](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports).
The example launches Linkwise with its in-memory backend. It uses no radio,
audio device, Hamlib server, or Winlink connection.

On macOS or Linux, use Git, the stable Rust toolchain installed through `rustup`,
a native linker, and Python 3.8 or later. Build the checked revision from a new
directory with the commands below.

```sh
git clone https://github.com/8r4n/linkwise.git
cd linkwise
git checkout --detach 957ff9717b962cac484f31ef8a8f5e1b5bb00c2a
cargo +stable build --locked --manifest-path rust/Cargo.toml --bin linkwise
```

From the clone root, run this Python standard-library client. It sends one
newline-delimited JSON-RPC message at a time, waits for the initialization
response, and confirms that the read-only tool appears in `tools/list` before
calling it. Use the negotiated protocol version and returned tool name when
configuring another local stdio client.

```sh
python3 - "${CARGO_TARGET_DIR:-rust/target}/debug/linkwise" <<'PY'
import asyncio
import json
import os
from pathlib import Path
import sys


async def main():
    env = {key: value for key, value in os.environ.items() if not key.startswith("LINKWISE_")}
    env["LINKWISE_RADIO_BACKEND"] = "simulated"
    server = await asyncio.create_subprocess_exec(
        str(Path(sys.argv[1]).resolve()), env=env,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
    )

    async def send(**message):
        server.stdin.write((json.dumps({"jsonrpc": "2.0", **message}) + "\n").encode())
        await server.stdin.drain()

    async def request(request_id, method, params):
        await send(id=request_id, method=method, params=params)
        while True:
            line = await asyncio.wait_for(server.stdout.readline(), timeout=5)
            if not line:
                raise RuntimeError(f"Linkwise closed stdout during {method}")
            reply = json.loads(line)
            if reply.get("id") == request_id:
                if "error" in reply:
                    raise RuntimeError(f"{method}: {reply['error']}")
                return reply["result"]

    try:
        protocol = "2025-06-18"
        initialized = await request(1, "initialize", {
            "protocolVersion": protocol, "capabilities": {},
            "clientInfo": {"name": "linkwise-quickstart", "version": "1"},
        })
        assert initialized["protocolVersion"] == protocol, initialized
        await send(method="notifications/initialized")

        tools = await request(2, "tools/list", {})
        name = "radio_get_state"
        names = {tool["name"] for tool in tools["tools"]}
        snapshots = {"radio_get_rx_telemetry", "radio_get_tx_telemetry",
                     "radio_get_audio_telemetry"}
        assert {name, "link_get_ptt_session"} | snapshots <= names, names
        reply = await request(3, "tools/call", {"name": name, "arguments": {}})
        assert not reply.get("isError", False), reply
        state = reply.get("structuredContent")
        if state is None:
            state = json.loads(reply["content"][0]["text"])
        assert state["status"] == "ok", state
        expected = {"radio_info": "Linkwise simulated radio (no hardware connection)",
                    "frequency_hz": 28120000, "mode": "USB", "ptt_asserted": False,
                    "state_revision": 0}
        observed = {key: state["data"][key] for key in expected}
        assert observed == expected, observed
        for request_id, tool in enumerate(sorted(snapshots), start=4):
            reply = await request(request_id, "tools/call", {"name": tool, "arguments": {}})
            result = reply.get("structuredContent") or json.loads(reply["content"][0]["text"])
            assert result["status"] == "unsupported", result
        print(f"MCP {protocol} discovered {name} and three telemetry tools")
        print(json.dumps(observed, sort_keys=True))
    finally:
        server.stdin.close()
        try:
            await asyncio.wait_for(server.wait(), timeout=5)
        except asyncio.TimeoutError:
            server.kill()
            await server.wait()
        if server.returncode != 0:
            raise RuntimeError(f"Linkwise exited with status {server.returncode}")


asyncio.run(main())
PY
```

Expected output from a fresh simulator process:

```text
MCP 2025-06-18 discovered radio_get_state and three telemetry tools
{"frequency_hz": 28120000, "mode": "USB", "ptt_asserted": false, "radio_info": "Linkwise simulated radio (no hardware connection)", "state_revision": 0}
```

The frequency and PTT values describe in-memory state. The example checks tool
discovery, a successful simulated read and the expected `unsupported`
status for all three hardware snapshots. For the separate inventory and
virtual-peer workflow, see [station inventory and shadow operation](#station-inventory-and-shadow-operation).

## Recommended call sequence

Use these steps for ordinary simulator and Hamlib control discovery.
For an attended attempt use the [supervisor workflow](#attended-ic-7200).
Its control catalog is empty by design.

1. Call `radio_get_state` to observe the current radio state and its
   `state_revision`.
2. Call `radio_get_controls` to discover controls for the selected backend.
   Choose a control only when `supported` is true. For reads, require
   `readable`; for writes, require `writable`.
3. Use the exact `control_id` returned by the server. Do not invent IDs or
   infer support from another radio model.
4. For a read, call `radio_get_control` with that ID. For a write, match the
   descriptor's `value_type` to the tagged `ControlValue` variant and respect
   its range and enum values. Pass the latest `state_revision` as
   `expected_state_revision` when available.
5. Inspect the complete result. A write is successful only when `status` is
   `ok`; use its returned state/readback and warnings to determine what was
   observed. A request being accepted is not proof of a later radio state or
   successful message transmission.

Example read-only discovery:

```json
{}
```

Call `radio_get_state`, then `radio_get_controls`. A control descriptor is
similar to:

```json
{
  "control_id": "frequency_hz",
  "supported": true,
  "readable": true,
  "writable": false,
  "value_type": "frequency_hz",
  "minimum": 7100000,
  "maximum": 7200000,
  "enum_values": [],
  "access_class": "read_only",
  "side_effect_class": "operational"
}
```

Fields and limits vary by backend and station profile. A descriptor with
`writable: false` must be treated as read-only; do not repeatedly retry a
denied write.

## Simulated bench PTT

The quickstart revision includes this backend. The bench process supplies one fixed simulated
radio and one startup session. It has no Hamlib connection, serial port,
audio playback or RF output. It rejects a simultaneous OLM profile.
The default simulator and the rigctld backend still deny key-up.

From the checkout root, with Rust 1.88 or newer and a native linker, run
the following tests. The second command launches the actual stdio executable
with temporary audit paths. Neither command needs a transceiver.

```sh
cargo test --locked --manifest-path rust/Cargo.toml --lib radio::bench
cargo test --locked --manifest-path rust/Cargo.toml --test olm_station stdio_bench
```

For manual inspection, configure an MCP stdio client to launch the following
command from the checkout root after a local build. Use a new private
directory for the log. The shell example assumes a Unix host.

```sh
cargo build --locked --manifest-path rust/Cargo.toml --bin linkwise
umask 077
work=$(mktemp -d) || exit 1
unset LINKWISE_OLM_CONFIG
LINKWISE_RADIO_BACKEND=simulated-bench LINKWISE_AUDIT_PATH="$work/audit.jsonl" \
    "${CARGO_TARGET_DIR:-rust/target}/debug/linkwise"
```

1. Call `link_get_ptt_session` with `{}`. Inspect `data.simulated_bench`.
   Stop if it is absent, null or outside `ready`. The server cannot issue
   a new session through MCP. It starts a 60-second clock at local launch.
2. Call `radio_get_state`. Expect 7,098,500 Hz USB, a 2,300 Hz filter,
   zero normalized power, PTT down and revision zero. The controls are
   locked throughout this exercise. These values apply only in memory.
3. Call `link_request_ptt_permit` with the returned `session_id` and
   `expected_state_revision` copied from the snapshot. A successful
   reservation spends the session's entire budget and returns
   `transmit_permit_id`. It expires five seconds after issuance. At least
   six seconds must remain at reservation time.
4. In the same process, call `radio_ptt_request` with `action` set to
   `key_up` and both returned identifiers. A valid request changes simulated
   PTT to asserted for at most one second of simulated time. No argument
   extends the interval. A second reservation or replay is denied.
5. To cancel at any stage, call `radio_ptt_request` with only
   `{"action":"key_down"}`. This closes the simulation even before issuance.
   It is safe to repeat. The OLM `link_abort_session` tool addresses a
   separate shadow attempt. It does not control this bench.
6. Read `radio_get_ptt_state` and `link_get_ptt_session` again. Expect
   `observed_state` false and phase `closed` after release or expiry.
   `remaining_ms` counts down to the current phase deadline. The status
   endpoint never returns a permit. Do not retry a lost response with a
   fresh grant. Inspect status and release.

The audit records request and result pairs. The normal PTT audit omits the
permit value. An unavailable log blocks issuance and assertion. Release
precedes audit I/O, so an audit error can accompany confirmed release.
The timer runs inside Tokio and state reads also check expiry. Scheduling
delays remain possible. A process exit discards all simulated state.
`watchdog_active` remains false. This exercise cannot establish physical
inhibition, power, antenna match, RF timing, emission or hardware release.
See the [qualification worksheet](../../tools/ic7200-qualification/bench.md)
for the independent measurements.

## Attended IC-7200

The Linux-only `attended-ptt` feature adds a separate `attended` backend
for the [local supervisor](../../tools/attended-ptt/README.md). **Key-up
on this route operates a real transmitter.** The engineering build
has no commissioned settings. Neither the simulator nor the rigctld
route can create or consume the supervisor's authorization.

The supplied [foreground client](../../tools/attended-ptt/client.py)
launches the approved binary with `LINKWISE_RADIO_BACKEND=attended`,
`LINKWISE_ATTENDED_SOCKET` set to the local one-session Unix socket and
a private `LINKWISE_AUDIT_PATH`. Both `LINKWISE_RADIO_WRITES` and
`LINKWISE_OLM_CONFIG` must be absent. The supervisor verifies the local
MCP process and the selected radio. It rejects arbitrary CAT writes.
The approved client owns the only supervisor connection. Do not start a
second MCP client, rigctld or serial reader against the station. The
[installation and offline tests](../../tools/attended-ptt/README.md)
cover the matching Linux executable, supervisor and player. The station
serves the phone controls over HTTPS. It does not expose MCP over
the network.

### Choose an attended operation

The station profile fixes the purpose before the MCP client starts.
The names below are profile values. MCP cannot pair the phone, choose a different load, tune the antenna, change gain,
accept a review or clear a lockout. Silent checks still assert PTT and
can produce RF.

| Profile purpose | Operator interface and scope |
| --- | --- |
| `dummy-silent`, `dummy-frame` | [Commissioning](../../tools/attended-ptt/PHONE.md#one-physical-attempt) on the bench. The frame requires an accepted silent review with matching settings. |
| `dummy-sweep` | [Phone-held gain sweep](../../tools/attended-ptt/PHONE.md#dummy-load-audio-sweep). One step per hold at 5%, 10%, 20% or 40% PCM gain. Stop on any ALC, forward above 1, a meter trip or a fault. |
| `dummy-pair-zero`, `dummy-pair-five` | [Matched playback comparison](../../tools/attended-ptt/PHONE.md#matched-playback-comparison). Two separate holds for digital zeros and 5% with a 1 s observation target and 1.2 s software limit. Normal timed release leaves `audio_complete` false. Only a completed, reviewed zero control can precede the 5% hold. |
| `dummy-alc-one` | [Single-count ALC check](../../tools/attended-ptt/PHONE.md#single-count-alc-check) at 5% only. After observed ALSA acceptance, allow one raw ALC 1. Stop on any earlier, higher or repeated positive reading or forward above 1. No gain advancement. |
| `dummy-alc` | [Silent control](../../tools/attended-ptt/PHONE.md#silent-dummy-load-alc-diagnostic) after a reviewed 5% lead-in stop on ALC 9. The codec is reserved with playback disabled and the switch on. |
| `dummy-alc-muted` | [Matched mute comparison](../../tools/attended-ptt/PHONE.md#matched-control-with-the-playback-switch-muted) after the reviewed unmuted control. The joined hardware playback switch must read off before keying and during PTT polls. |
| `reception-check` | [Unscored on-air check](../../tools/attended-ptt/PHONE.md#separate-unscored-antenna-check). One phone-held frame. Receiver preparation and station identification are separate from MCP. |
| `field-frame` | Console-only qualification path with its own acceptance requirements. |

The optional [nominal 40% RF comparison](../../tools/attended-ptt/PHONE.md#nominal-40-rf-with-80-audio)
uses `reception-check` with a mandatory phone hold, 80% audio, radio
USB level 239 and a locked −20 dB mixer. The profile binds a single USB
dial of 7.096500, 14.105000 or 14.113500 MHz. The signal center is 1,500 Hz
above that dial. For 60% audio, use [7.096500 MHz USB](../../tools/attended-ptt/PHONE.md#reduced-drive-at-7098000-mhz)
with nominal 25% RF or [14.113500 MHz USB](../../tools/attended-ptt/PHONE.md#reduced-drive-at-14115000-mhz)
with nominal 25% or 40% RF.
Both options retain the same mixer lock, receiver
check, meter stops and release deadline. A new approval and waveform
are required for each attempt. Confirm local clearance and tuner match on the selected
band. A different channel needs its own authorization. The supervisor
verifies power code 63 for 25% or 102 for 40%. Neither can establish
watts. Only these setting-only comparisons can specify
the alternate forward ceiling of 95. It trips on the first observed
code of 96 or higher. A profile set to 83 still trips at 84. The
[offline comparison](../../tools/attended-ptt/README.md#replay-the-forward-stop-offline)
covers recorded samples only. MCP cannot raise the power or adjust the
meter trips. A trip spends the single attempt.

The sweep and all ALC checks are phone-only diagnostics. They use
LOW on a direct dummy load with tuner bypass. The playback-disabled controls have a
300 ms software limit and stop above raw ALC 9, forward 1 or the
configured SWR limit. They require a new profile, a fresh phone hold
and a zero-only reference. Neither can authorize a higher gain or
change the sweep threshold. The muted test restores attenuation
before checking receive and enabling the playback switch again.

### PTT and recovery

The following sequence describes the supplied client's exchange.
Only the operator can initiate the attended workflow.

1. Read `link_get_ptt_session` and match `attended` to the approved purpose,
   frame ID and digest. Read `radio_get_state` for the session revision.
2. Reserve one permit with `link_request_ptt_permit`. Key-up requires both
   IDs within five seconds. The client calls `radio_ptt_request` with
   `action` set to `key_up`. The reply describes the initial assertion.
3. While keyed, answer the current session's `heartbeat_nonce` using
   `link_attended_heartbeat` with `session_id` and `nonce`. The client polls
   every 75 ms plus processing time. Each challenge expires in 500 ms and is
   consumed once. No heartbeat can extend the burst deadline.
4. Read the final `phase`, `fault`, `audio_complete`, `ptt_released` and
   `rf_verified` separately. CI-V release alone cannot establish RF
   cessation. A concurrent stop can interrupt the transport. Treat
   missing or conflicting evidence as unknown and use the local stop.
   Never reconnect to retry the attempt.

`link_get_ptt_session` returns the active attempt under `data.attended`.
The phase normally moves from `armed` through `permitted` and `keyed`
to `closed` or `faulted`. The top-level `data.physical_key_up_enabled`
is true only in `permitted`. It can be false while PTT is asserted.
`remaining_ms` tracks the authorization window. Use the permit's
`valid_for_ms` and `max_key_up_ms` for the permit lifetime and burst limit.
The supervisor sets a 300 ms limit for silent checks and 6.2 seconds
for frame attempts. It reserves 100 ms for a final serial transaction.
These software limits cannot establish physical RF duration.
Both watchdog indicators remain false. The heartbeat depends on the
host and supplies no independent power cutoff.

Use `radio_get_state` before key-up only. During an active burst the
supervisor rejects that request and stops the attempt. A direct
`radio_get_ptt_state` also reads the serial port. Use the supplied
client’s session and heartbeat results for ongoing observation.

For a software stop, `radio_ptt_request` accepts `{"action":"key_down"}`
without a permit. Releasing the phone hold or pressing STOP also
requests cancellation. If release is uncertain, use the independent
local power stop immediately. A disconnected client cannot verify RX.
Keep the private journal. The operator uses `review` for bench stages,
`check-review` for the unscored antenna check and `sweep-review` for
the sweep and all ALC checks. These phone actions can only review
an existing incident. The console uses `recover`. A review cannot
convert a fault into a pass or restore a spent permit.

### Attended meter telemetry

Read `link_get_ptt_session` at `data.attended.meters` or the heartbeat
response at `data.meters`. These are snapshots of the supervisor's
scheduled CI-V polls. Reading a session does not refresh its heartbeat,
issue a CAT write or trigger another poll. A missing meter is null until
sampled. Older supervisors can omit the whole object.

Each of `forward`, `swr` and `alc` has four integer fields. `latest` and
`peak` are raw meter codes (0–255), `samples` counts valid readings and
`elapsed_ms` times the latest reply relative to the first confirmed TX
reply. The readings are sequential. Peaks include the keyed lead-in and
remain available after release in the session result. Consult the journal
for individual times relative to audio start. The supervisor rejects a
malformed BCD reply. These readings cannot establish watts or RF release.
See the [dummy-load sweep](../../tools/attended-ptt/PHONE.md#dummy-load-audio-sweep)
for the separate unscored diagnostic.

### Reading radio and audio snapshots

Call any of the three telemetry tools below with `{}`. Inspect
`data.fields` and check each field's `validity`, `age_ms`, `phase`,
`unit` and `source` before using its `value`. Missing values are null.
The attended snapshot includes a session ID. The host computes sample
UTC from monotonic observations and a wall clock reading at snapshot
time. Age is relative to that snapshot. The clocks do not establish
absolute RF timing.

* **TX** keeps the requested power code, the readback code and
  `RFPOWER` (setpoint fraction) separate from the forward, SWR and ALC
  meter replies. Raw CI-V replies are hex strings with leading zeros.
  Decode BCD meter digits as decimal. The IC-7200 Hamlib 4.7.2 model 3061
  curve reports nominal watts in `RFPOWER_METER_WATTS` and a fraction
  of 100 W in `RFPOWER_METER`. Codes 0 and 1 overlap the silent control and give no estimate.
  The `swr_ratio` field requires a forward code of at least 21, the first nonzero
  model knot, and two fresh readings within 150 ms in the same phase.
  This reporting convention leaves the raw trip limits unchanged.
* **Audio** records both input selections, data mode, USB gain, software
  gain and scaled PCM peak, RMS and full-scale sample count. The sweep
  and all ALC checks record `left_db`, `right_db`, `left_muted` and
  `right_muted`. The two mute fields reflect one joined hardware switch.
  Compare `play`, `alsa_first` and `drained` in milliseconds after the TX
  reply. These reflect the host request, first accepted frames and
  observed completion. Interrupted counts are lower bounds. Underruns
  are unknown on an unconfirmed exit. RF onset remains unknown.
* **RX** reads advertised rigctld controls sequentially in one revision
  without requesting PTT or DCD. A broken connection aborts the snapshot.
  The attended route uses cached preflight samples from `operator-start`,
  `dummy-sweep` and the ALC diagnostics. Other profiles can have
  missing receiver fields.
  Strength is signed dB relative to S9. The IC-7200 preamp dB value is a
  nominal model mapping. Use `preamp_enabled` for the CI-V switch state.

Attended requests use the existing serial owner's cache. They neither
refresh a heartbeat nor request additional meter polls. Readings can
span preflight, keyed lead-in, requested playback, ALSA playback and
release. Allow for sequential sampling. Meter, PTT and mixer fields
become stale after 400 ms. Radio configuration readbacks and RX
fields become stale after five seconds. Historical events remain in the local result journal.

### Interpret a silent result

Use the session summary for counts and peaks. Use telemetry for the
last observation and the private journal for the full sequence. For
example, these are the arguments to a read-only MCP `tools/call` on
the existing attended connection.

```json
{"name": "radio_get_tx_telemetry", "arguments": {}}
```

A single field at `data.fields.alc` can look like this illustrative
sample. Its phase describes when the host received the reply.

```json
{
  "value": "0009",
  "unit": "CI-V hex",
  "source": "CI-V 1513",
  "sampled_at_utc": "2026-12-24T01:05:14.500000+00:00",
  "age_ms": 82,
  "validity": "valid",
  "phase": "lead_in"
}
```

| Evidence | Interpretation |
| --- | --- |
| `meters.alc.peak` is `9`, the latest raw sample is `"0009"` | The summary uses integers and telemetry preserves the raw digits. A peak can precede audio. |
| `phase` is `lead_in` and `play` is null | The supervisor observed the meter while keyed before any recorded play request. |
| `play_requested` versus `playback` | The latter starts at the first ALSA acceptance. Neither proves RF onset. |
| `audio_complete` is false on a closed silent check | Playback was intentionally disabled. Check `purpose`, `fault` and `ptt_released` independently. |
| A meter is null or a field is `missing`, `unsupported` or `stale` | Do not fill in zero or treat the field as a current measurement. |
| `silent_range`, `insufficient_forward`, `nominal` or `lower_bound` | Respect the estimate or limitation. These values cannot certify output watts, SWR or completed playback. |

The [recorded comparison](../../lab-notes/2026-12-23-bench-operator.md#24-december-utc--hardware-mute-comparison)
returned ALC codes 9 and 9 with the switch on, then 7 and 8 muted.
Each run had playback disabled. This single pair cannot establish an
offset to subtract. Keep the raw readings. Run the [offline journal
audit](../../tools/attended-ptt/README.md#compare-saved-alc-and-forward-readings)
after the session to compare individual sample times without reopening
the radio. Keep device IDs, pairing codes, permits and journals private.

## Tool reference

This table covers the 13 radio and PTT tools. The 13
[station tools](#station-inventory-and-shadow-operation) cover
inventory, ranking and shadow sessions.

| Tool | Purpose | Inputs / important behavior |
| --- | --- | --- |
| `radio_get_tx_telemetry` | Read attended TX configuration and raw and nominal meter views. | No arguments. Attended only. |
| `radio_get_audio_telemetry` | Read input, mixer, scaled PCM and ALSA evidence. | No arguments. Attended only. |
| `radio_get_rx_telemetry` | Read strength, gain, passband, PBT and DSP. | No arguments. Rigctld or attended preflight. |
| `radio_get_state` | Observe common radio state. | No arguments. Returns per-field errors, timestamp, and Linkwise-local `state_revision`. |
| `radio_get_controls` | Get the concise discovered control catalog. | No arguments. Use descriptor flags, ranges, enums, and exact IDs to select controls. |
| `radio_get_capabilities` | Get catalog plus raw backend capability dump. | No arguments. Use for diagnostics; the raw dump may be large. |
| `radio_get_control` | Read one control. | `{ "control_id": "<exact ID from catalog>" }`. Returns a tagged `ControlValue`. |
| `radio_set_control` | Request a policy-checked write. | `{ "control_id": "<exact writable ID>", "value": <tagged ControlValue>, "expected_state_revision": <latest revision or null> }`. Physical writes need server-side configuration and can still be denied. |
| `radio_get_ptt_state` | Observe PTT and route/watchdog metadata. | No arguments. `watchdog_active` is currently false. |
| `link_get_ptt_session` | Read local inhibit flags and session. | No arguments. Does not refresh the heartbeat. |
| `link_request_ptt_permit` | Reserve one permitted burst. | Requires `session_id` and `expected_state_revision`. |
| `radio_ptt_request` | Request release or one authorized assertion. | Key-down needs no permit. |
| `link_attended_heartbeat` | Answer one current challenge. | Denied outside the attended backend. |

Every tool returns an `ApiResult` envelope with `status`, optional `data`,
`warnings`, `errors`, timestamps, and request/correlation IDs. For writes,
`status: "ok"` means the adapter completed its operation and returned
readback; it does not mean an end-to-end radio session or message succeeded.

PTT request shape, for clarity:

```json
{
  "action": "key_down",
  "session_id": null,
  "transmit_permit_id": null
}
```

`action` is `key_up` or `key_down`. The bench simulator and attended backend
use separate session and permit identities. Raw rigctld key-up is denied.

Common non-`ok` statuses include:

| Status | Meaning | Client response |
| --- | --- | --- |
| `denied` | Local policy rejected the request, such as disabled writes, disallowed value, PTT asserted, or stale revision. | Do not retry unchanged. Refresh state/catalog or explain that policy blocks the request. |
| `unsupported` | The backend/control does not expose the requested operation or value. | Choose a listed supported control; do not emulate it. |
| `unavailable` | The requested readback is absent or the backend connection failed. | Report the interruption; retry only after checking current state and avoiding duplicate actuation. |
| `readback_mismatch` | Observed value did not match the requested value. | Treat radio state as uncertain; read state and the specific control before any further action. |
| `ptt_release_unconfirmed` | The backend accepted the release request and could not verify receive state. | Treat transmitter state as unknown and check the station independently. |
| `audit_failure` | An action could not be recorded or its completion could not be logged. | Treat outcome as uncertain. Read state before any retry. |
| `failed` | Protocol or other adapter error. | Include the returned error and correlation ID; refresh state before retrying a write. |

## Receive-only readback

Set `LINKWISE_RADIO_BACKEND=rigctld` and `LINKWISE_RIGCTLD_ADDR` to
the station's private Hamlib endpoint in `host:port` form. Leave
`LINKWISE_RADIO_WRITES` unset. After initialization, use these
`tools/call` parameters for a receiver snapshot.

```json
{"name": "radio_get_rx_telemetry", "arguments": {}}
```

Check the [individual fields](#reading-radio-and-audio-snapshots) even
when the request succeeds. For controls beyond that snapshot, discover
the catalog with `radio_get_controls`.

Check `readable` before requesting an ID. The optional `read_reason` explains
why a getter is absent or may depend on current conditions. `supported`
retains the backend declaration. On IC-7200 model 3061 with Hamlib 4.7.2
the driver lacks a parameter getter and ARO handling. MON, TONE and TSQL
may return `command_rejected` with Hamlib status -9. Split reads require
usable split data. Zero frequency and empty mode are unavailable.

Use `error_code` and optional `hamlib_status` on error envelopes. For example,
the PTT-disabled profile returns this subset from `radio_get_ptt_state`
and a direct `radio_get_control` request for `ptt`.

```json
{"status":"unavailable","error_code":"readback_unavailable","hamlib_status":-11,"data":null}
```

The matching snapshot carries `ptt_asserted: null` and
`field_error_codes.ptt_asserted = readback_unavailable`. Keep PTT unknown.
Use `field_errors` for display. Discard interrupted snapshots and request a
fresh read after reconnect. Never substitute a previous value for missing
data. The response timestamp dates the snapshot, not each physical field.
Tagged payloads retain their wire names. Catalogs now use the actual tags
`rf_power_fraction`, `ptt_state`, `passband_hz`, `text` and `antenna_index`
for power, PTT, passband, VFO and antenna respectively.

Hamlib may select VFO A at startup even with writes disabled. See the
[receive sweep procedure](../../tools/ic7200-qualification/observe.md)
for verification and limitations.

## Tagged control values

`radio_set_control.value` uses a tagged union. The `type` identifies the
variant and `value` contains its payload. Use only a variant compatible with
the selected descriptor. Each line below is a separate example.

```jsonl
{ "type": "frequency_hz", "value": 7100000 }
{ "type": "mode", "value": "USB" }
{ "type": "rf_power_fraction", "value": 0.2 }
{ "type": "number", "value": 0.5 }
{ "type": "boolean", "value": true }
{ "type": "text", "value": "VFOA" }
{ "type": "passband_hz", "value": 2400 }
{ "type": "integer", "value": 3 }
{ "type": "split_vfo", "value": { "enabled": true, "tx_vfo": "VFOB" } }
{ "type": "antenna_index", "value": 1 }
{ "type": "signed_hertz", "value": -250 }
{ "type": "mode_passband", "value": { "mode": "USB", "passband_hz": 2400 } }
```

Examples of ID-to-type mappings include `frequency_hz` → `frequency_hz`,
`mode` → `mode`, `level:RFPOWER` → `number`, `function:NB` → `boolean`,
`vfo` → `text`, `split_vfo` → `split_vfo`, `rit_hz`/`xit_hz` →
`signed_hertz`, and `split_mode` → `mode_passband`. The descriptor's
`value_type`, `minimum`, `maximum`, and `enum_values` take precedence over
these examples. `rf_power_fraction` is Linkwise's normalized 0.0–1.0 form;
generic Hamlib level values use the backend's reported scale.

Example write request shape (only valid if the live descriptor says the
control is writable and the configured policy permits the value):

```json
{
  "control_id": "frequency_hz",
  "value": { "type": "frequency_hz", "value": 7100000 },
  "expected_state_revision": 4
}
```

## Policy and limits

- The default backend is the in-memory simulator. It supports only its
  documented frequency, mode, and RF-power operations; it has no hardware
  route and always denies key-up.
- Hamlib CAT writes are disabled unless `LINKWISE_RADIO_WRITES=true` and
  station-profile values are configured. Frequency, mode, and RF-power
  writes require their applicable limits. Additional Hamlib controls also
  require their exact ID in `LINKWISE_ENABLED_HAMLIB_CONTROLS`.
- The adapter denies CAT writes while PTT is asserted, checks the optional
  local state revision, and verifies write readback. A revision is maintained
  by this Linkwise process and may not detect a change made by another
  controller.
- The default build denies physical key-up. The optional attended route
  requires a locally approved attempt and an independent manual stop.
  No backend is qualified for unattended RF transmission.
- Tool descriptions, annotations, or an AI prompt do not enforce safety.
  Server policy is authoritative, and non-`ok` results must be respected.

## Implementation scope

The catalog is backend-discovered and includes common controls plus generic
Hamlib levels, functions, and parameters. Memory contents/records, vendor
extension invocation, typed parameter enums, some non-control rig operations,
external-controller revision tracking, autonomous transmit authorization
and independent watchdog integration remain incomplete. The shadow station below can
supervise a local virtual BW500 and B2F peer fixture. Commissioned radio
operation and live Winlink gateway sessions require separate qualification.

## Station inventory and shadow operation

Set `LINKWISE_OLM_CONFIG` to the installed station JSON file. Relative paths
inside the profile resolve beside that file. The process running MCP reads
from those paths and holds an exclusive lock on the journal directory. Keep
that directory and the configured import files under the station owner's
control.

```json
{
  "version": 1,
  "inventory_path": "inventory.json",
  "forecast_path": null,
  "journal_dir": "journal",
  "refresh_seconds": 15,
  "inventory_max_age_seconds": 3600,
  "report_max_age_seconds": 7200,
  "service_codes": ["PUBLIC"],
  "dial_ranges": [{ "min_hz": 7000000, "max_hz": 7300000 }],
  "shadow": {
    "scenario_path": "scenario.json",
    "prepare_seconds": 20,
    "grant_seconds": 10,
    "session_seconds": 30,
    "cooldown_seconds": 60,
    "switch_cost_bp": 200
  }
}
```

With `shadow: null`, the station serves inventory and rankings. To exercise
session operations, leave `LINKWISE_RADIO_BACKEND` at `simulated` and supply the
`shadow` block. The shadow station owns all simulated tuning and keeps RF
power at zero. It can use scripted outcomes or run two virtual BW500 modems
with a private B2F attachment fixture.

The inventory is a version 1 JSON object with `source`, RFC 3339 `as_of`,
`complete`, and `channels`. Each channel supplies `gateway`, `protocol`,
`service_code`, `dial_hz`, `center_hz`, `bandwidth_hz`, and RFC 3339
`reported_at`. Supply `null` for fields the source cannot establish. At least
one frequency must be known to identify the channel. The initial session
profile uses `VARA-HF`, an explicit 500 Hz bandwidth, and USB. Source time,
equipment scope, and reported gateway freshness are separate checks. Publish
new imports by writing a temporary file in the same directory and renaming it
over the old one.

```json
{
  "version": 1,
  "source": "shadow fixture",
  "as_of": "2026-11-25T20:00:00Z",
  "complete": true,
  "channels": [{
    "gateway": "TEST-1",
    "protocol": "VARA-HF",
    "service_code": "PUBLIC",
    "dial_hz": 7100000,
    "center_hz": 7101500,
    "bandwidth_hz": 500,
    "reported_at": "2026-11-25T20:00:00Z"
  }]
}
```

Set both timestamps to the fixture's actual UTC time for a fresh shadow run.
For a real import, preserve the publisher's snapshot and report times. Pat's
CLI listing omits the source and report times this contract requires. Import
from a commissioned publisher with documented fields. [Pat RMS listing implementation](https://github.com/la5nta/pat/blob/v1.0.1/cli/rmslist.go#L55-L81)

Use the channel ID from `link_rank_gateways` to key the shadow scenario.
For the example inventory, `scenario.json` is as follows.

```json
{
  "version": 1,
  "channels": {
    "TEST-1/VARA-HF/PUBLIC/7100000/7101500/500": {
      "duration_ms": 500,
      "modem_connected": true,
      "client_transfer": true,
      "release_confirmed": true
    }
  }
}
```

An omitted scenario channel times out. For the managed virtual BW500 backend,
remove `scenario_path` and merge the following object into the `shadow` block. Point
`modem_path` at the trusted local build of `linkwise-modemd` and use the pinned
profile returned by `python3 tools/fetch-modem-profile.py`.

```json
{
  "virtual_bw500": {
    "modem_path": "/path/to/linkwise-modemd",
    "waveform_profile": "/path/to/bw500-level4.json",
    "local_call": "N0CALL"
  }
}
```

The managed backend requires a distinct BW500-compatible peer callsign in the
inventory. It starts two one-shot modem processes on ephemeral loopback ports.
Each child receives a fresh private capability on stdin. Its command and DATA
sockets form one reservation. Both sockets and the virtual audio socket must
present that child's capability within the same five-second attachment window.
The station starts the P2P exchange after all three attach.
A completed result includes both fixture attachment
hashes and the waveform profile hash. The receipt and release fields describe
the loopback session and simulated station. CMS and recipient status remain
unknown. `link_get_status` reports attachment, peer connection, and cleanup
progress. The session budget bounds the exchange. Abort and timeout allow a
five-second cleanup grace period. If cleanup is still unconfirmed, the station
reports a fault and inhibits new preparations.

To supply forecasts, set
`forecast_path` to a version 1 object with a `forecasts` array. Each record
has `channel_id`, `model` (`VOACAP`), `model_revision`, `inputs_id`,
`issued_at`, `valid_from`, `valid_until`, and `reliability_bp` (0–10,000).
A forecast is active from `valid_from` inclusive to `valid_until` exclusive.
The latest active issue per channel contributes to ranking. Two active records
for the same channel and issue time make the import ambiguous, even if a
later issue also exists. An invalid or unavailable import sets
`forecast_warning` and leaves all utilities unknown. A valid file can omit
a channel or have no active window for it. That channel has null `forecast`
and `utility_bp` without a file warning. Eligible unscored channels follow
scored channels, ordered by report recency and then channel ID.

Inventory and report ages include their configured maximum. Inspect
`exclusions` for stale reports and `refresh_error` for failed collection.
A partial initial snapshot is visible but ineligible. After a complete
snapshot, a partial or failed refresh retains the previous records and
source time, marks the inventory stale and prevents selection until recovery.

1. Call `winlink_refresh_inventory` or read the scheduled result using
   `winlink_get_inventory_summary`. Use `winlink_get_gateway_channels` for
   a callsign's channel records.
2. Call `link_rank_gateways`. Inspect `decision`, exclusions, and the returned
   `ranking_id`. Pass that ID back with `offset` and `limit` to page the
   immutable ranking later, including after restart.
3. In shadow mode, call `link_prepare_candidate` with `ranking_id` and
   `channel_id`, then `link_request_session_authorization` with the returned
   `prepared_id`. A new inventory snapshot or changed radio revision
   invalidates preparation.
4. Call `link_start_session` with `prepared_id` and `grant_id`. The tool
   returns an `attempt_id` before the terminal result is available. A retry
   with the same pair returns the original attempt, including after restart.
5. Read `link_get_status`, `link_get_session`, `link_get_history`, or
   `link_get_metrics`. Use `link_abort_session` to cancel the current attempt.
   A simulated release fault inhibits further preparation for the running
   process. The journal records interrupted attempts on restart. It retains
   identifiers and stage outcomes without message bodies.

Call the read-only `link_replay_ranking` tool with a retained `ranking_id` to
independently recompute its decision, ordering, exclusions and score fields.
New rankings retain a versioned, hash-checked input bundle containing the
evaluation time, profile configuration, inventory and forecast values, and
relevant attempt history. Replay uses those retained values even after the
source files or current profile change. It reports unavailable evidence for
older rankings without a bundle. If the ranking implementation fingerprint
changes, the recorded page remains available but recomputation requires
the original implementation. Historical replay grants no authority to
prepare or execute an old candidate under a new profile.

The separate [station policy benchmark](../../docs/testing/station-policy-evaluation.md)
uses these station methods with virtual time and simulated outcomes. Evaluator
controls and hidden outcomes are outside the production MCP tool surface.

Run the station regression on generated fixtures with
`cargo test --locked --manifest-path rust/Cargo.toml --test olm_station`.
Run the managed waveform case with the pinned profile.

```sh
LINKWISE_BW500_PROFILE=$(python3 tools/fetch-modem-profile.py) \
  cargo test --locked --manifest-path rust/Cargo.toml --test olm_station managed_virtual_bw500 -- --ignored
```
See the [station integration status](../../docs/architecture/station-integration-status.md)
for the actual modem, live RMS/CMS, and hardware acceptance gates.
