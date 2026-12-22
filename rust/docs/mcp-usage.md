# Using the Linkwise radio MCP server

The stdio server exposes typed radio observation, backend-dependent CAT
controls, and optional station inventory and shadow sessions. Physical key-up
remains disabled. Use `radio_get_controls` and MCP tool discovery for the
capabilities of the installed backend.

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
git checkout --detach 7418667cfd174dc119211e8ef13dd20026de510e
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
        assert any(tool["name"] == name for tool in tools["tools"]), tools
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
        print(f"MCP {protocol}; tools/list includes {name}")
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
MCP 2025-06-18; tools/list includes radio_get_state
{"frequency_hz": 28120000, "mode": "USB", "ptt_asserted": false, "radio_info": "Linkwise simulated radio (no hardware connection)", "state_revision": 0}
```

The frequency and PTT values describe in-memory state. The example checks tool
discovery and a successful simulated read. For the separate inventory and
virtual-peer workflow, see [station inventory and shadow operation](#station-inventory-and-shadow-operation).

## Recommended call sequence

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

Use the revision containing this section. The earlier pinned quickstart
predates the bench tools. The bench process supplies one fixed simulated
radio and one startup session. It has no Hamlib connection, serial port,
audio playback or RF output. It rejects a simultaneous OLM profile.
The default simulator and the physical backend still deny key-up.
The following walkthrough uses the normal scenario.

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
unset LINKWISE_OLM_CONFIG LINKWISE_BENCH_SCENARIO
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
delays remain possible. Ordinarily a process exit discards the simulated
state. The optional freeze exercise below retains its recovery journal.
`watchdog_active` remains false. This exercise cannot establish physical
inhibition, power, antenna match, RF timing, emission or hardware release.
See the [qualification worksheet](../../tools/ic7200-qualification/bench.md)
for the independent measurements.

### Simulated watchdog and APC cutoff

Run the two tests above with `cargo test --offline --locked` after the
dependencies have been cached. For an interactive fault exercise, use the
same private log setup and start a fresh stdio process for each scenario.

```sh
LINKWISE_RADIO_BACKEND=simulated-bench LINKWISE_BENCH_SCENARIO=stuck_ptt \
    LINKWISE_AUDIT_PATH="$work/stuck.jsonl" \
    "${CARGO_TARGET_DIR:-rust/target}/debug/linkwise"
```

Only the local launcher selects the scenario. An unknown value or an
explicit scenario on another backend stops startup. This simulation has
no command path to the [APC utility](https://github.com/8r4n/linkwise/pull/192),
a UPS, the system watchdog or a radio.

Follow steps 1–4 above. Either request key-down immediately or remain
silent past the one-second deadline. Read `link_get_ptt_session` and
inspect `simulated_bench.stop`. Its `cause` records the first stop as
`key_down`, `watchdog` or `operator_cutoff`. The table covers a keyed
burst ended through key-down or the deadline.

| Startup scenario | PTT after release attempt | Simulated APC outcome | Off requests | Virtual bank |
| --- | --- | --- | --- | --- |
| `normal` (default) | Released | No cutoff needed | 0 | On |
| `stuck_ptt` | Asserted | Accepted | 1 | Off |
| `readback_lost` | Unknown | Accepted | 1 | Off |
| `cutoff_unavailable` | Asserted | No command sent | 0 | On |
| `cutoff_timeout` | Asserted | Outcome unknown | 1 | Unknown |
| `accepted_still_on` | Asserted | Accepted | 1 | On |
| `host_freeze` | Unknown | No command sent | 0 | Unknown |

To exercise a manual stop, call `link_simulate_apc_cutoff` with only
`{"session_id":"<current simulated session>"}`. It cancels an unused
permit or tries release before the simulated cut. A wrong session,
a normally closed session or any other backend is denied. Repeated
requests return the latched fault. There is no power-on command.

A failed release yields `ptt_release_unconfirmed` on key-down. The
operator tool reports `simulated_cutoff_unconfirmed` if PTT was clear
but simulated power removal failed. Read `stop.ptt_after_release` for
the historical observation. If simulated power disappears or becomes
unknown, current PTT is null in `radio_get_state` and the dedicated
PTT read is unavailable. A bank acknowledgment alone cannot establish
release. `stop.cutoff.power_verified` is always false. The `faulted`
phase blocks further permits and replay, including after a late timer.
A fresh process starts a new simulation and rejects the old identifiers.

PTT completion records include the stop snapshot if already present.
The operator tool appends a separate audit record after acting. A timer
expiry alone updates in-memory state. Read it before closing the process.
The host-freeze case models lost control while the test harness continues
to run. It does not hang or reboot the computer. None of these exercises
qualify an independent watchdog or provide measured RF release times.

### Simulated Jetson freeze and automatic cutoff on recovery

Run the Linux process test from the checkout root with cached dependencies,
a working Rust toolchain, the `kill` executable and a readable `/proc`.
It uses a temporary directory and the locally built MCP binary.

```sh
cargo test --locked --offline --manifest-path rust/Cargo.toml \
    --test olm_station stdio_bench_complete_freeze_recovers_before_mcp
```

The harness suspends only its own simulated child process for at least
1.2 seconds. This exceeds the one-second PTT deadline. The harness then
kills the stopped child, starts its replacement and checks the cutoff
record **before sending MCP initialization**. There is no APC action while
the child is frozen. The harness stands in for the watchdog and boot
process. It neither measures the Jetson reset interval nor operates a UPS.

#### Repeat the freeze test at different simulated timeouts

For an optional two-minute wall-clock comparison, run the following
from the same checkout with the same Linux prerequisites.

```sh
cargo test --locked --offline --manifest-path rust/Cargo.toml \
    --test olm_station stdio_bench_watchdog_sweep -- \
    --ignored --nocapture --test-threads=2
```

One process test uses 120 seconds. A second runs five rounds each at
1, 2, 5 and 10 seconds. Each run suspends only a disposable MCP child.
It must remain stopped with no dispatch. Recovery must record exactly
one simulated off request, show the virtual bank off, keep PTT unknown
and reject replay. A further restart must reuse the existing receipt.
The ordinary 1.2-second regression still runs without the ignored tests.

Each passing trial prints `freeze_result` and JSON. `requested_ms` is
the suspension target. `suspended_us` runs from observation of the
stopped state until the harness initiates child termination.
`restart_to_receipt_us` includes terminating and reaping the old process,
launching the replacement, journal work and polling for the new receipt
at 1 ms intervals. `freeze_to_receipt_us` covers both intervals.
The host OS stays running. These results exclude hardware watchdog
expiry, board reboot, service startup, USB enumeration, relay operation
and DC decay. They cannot qualify a physical safety deadline.

#### Set up a private recovery exercise

For a private manual exercise, use these environment settings for the
initial launch and every simulated restart. Use a new, empty directory
on local storage for each independent exercise. Keep the same absolute
path across the restarts of one exercise.

```sh
umask 077
work=$(mktemp -d) || exit 1
mkdir "$work/recovery" || exit 1
unset LINKWISE_OLM_CONFIG
export LINKWISE_RADIO_BACKEND=simulated-bench
export LINKWISE_BENCH_SCENARIO=host_freeze
export LINKWISE_BENCH_RECOVERY_DIR="$work/recovery"
export LINKWISE_BENCH_RECOVERY_APC=normal
export LINKWISE_AUDIT_PATH="$work/bench.jsonl"
```

Use the stdio launch and one-use permit sequence above. The first
process locks the journal. Before asserting PTT it saves `before_key_up`
with the session UUID and no permit. A failed write prevents assertion.
A permit alone leaves no interruption record. The host-freeze scenario
always leaves release unconfirmed after assertion.

On the next launch with this journal, the simulator assumes a reset and
immediately records `dispatching`, requests simulated bank shutoff, then
saves `completed`. This is triggered by an interrupted assertion on any
restart of the exercise. It does not check a hardware reset-cause register.
No MCP client, additional permit, system service or real NUT credentials
are required for the decision. The three numbered JSON records survive
process exit. Never reuse an OLM station journal or edit the records.

Read `link_get_ptt_session` after recovery. Expect `phase = faulted`,
`stop.cause = watchdog_recovery` and an unknown PTT observation. Inspect
`stop.cutoff` and `recovery`. The optional `LINKWISE_BENCH_RECOVERY_APC`
setting selects the simulated response at dispatch time.

| Recovery setting | Expected recorded result | Simulated bank |
| --- | --- | --- |
| `normal` (default) | One request accepted | Off |
| `accepted_still_on` | One request accepted | On |
| `cutoff_timeout` | One request, unknown outcome | Unknown |
| `cutoff_unavailable` | No command sent | On |

A later restart reuses the receipt. A second crash between dispatch
intent and receipt leaves `dispatch_uncertain` and a null cutoff record.
The simulator never retries an uncertain command or re-arms this session.
A busy, missing or malformed journal directory prevents startup. Losing
or replacing the journal defeats continuity. There is no physical
inhibit, boot service, USB operation or evidence of RF cessation here.

## Tool reference

| Tool | Purpose | Inputs / important behavior |
| --- | --- | --- |
| `radio_get_state` | Observe common radio state. | No arguments. Returns per-field errors, timestamp, and Linkwise-local `state_revision`. |
| `radio_get_controls` | Get the concise discovered control catalog. | No arguments. Use descriptor flags, ranges, enums, and exact IDs to select controls. |
| `radio_get_capabilities` | Get catalog plus raw backend capability dump. | No arguments. Use for diagnostics; the raw dump may be large. |
| `radio_get_control` | Read one control. | `{ "control_id": "<exact ID from catalog>" }`. Returns a tagged `ControlValue`. |
| `radio_set_control` | Request a policy-checked write. | `{ "control_id": "<exact writable ID>", "value": <tagged ControlValue>, "expected_state_revision": <latest revision or null> }`. Physical writes need server-side configuration and can still be denied. |
| `radio_get_ptt_state` | Observe PTT and route/watchdog metadata. | No arguments. `watchdog_active` is currently false. |
| `link_get_ptt_session` | Read local inhibit flags and any simulated lease. | No arguments. Does not access hardware. |
| `link_simulate_apc_cutoff` | Exercise a simulated whole-bank stop. | Current bench `session_id` only. Latches the fault. |
| `link_request_ptt_permit` | Reserve one simulated burst. | Requires `session_id` and `expected_state_revision`. |
| `radio_ptt_request` | Request release or simulated assertion. | Key-down needs no permit. Only the explicit bench simulator can assert. |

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

`action` is `key_up` or `key_down`. Only the simulated bench consumes
the two IDs. A physical key-up request is always denied.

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
the selected descriptor:

```json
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
- Physical CAT writes are disabled unless `LINKWISE_RADIO_WRITES=true` and
  station-profile values are configured. Frequency, mode, and RF-power
  writes require their applicable limits. Additional Hamlib controls also
  require their exact ID in `LINKWISE_ENABLED_HAMLIB_CONTROLS`.
- The adapter denies CAT writes while PTT is asserted, checks the optional
  local state revision, and verifies write readback. A revision is maintained
  by this Linkwise process and may not detect a change made by another
  controller.
- `radio_ptt_request` denies physical key-up. Its request
  fields do not constitute authorization. `radio_get_ptt_state` currently
  reports `watchdog_active: false`; do not use this prototype to transmit.
- Tool descriptions, annotations, or an AI prompt do not enforce safety.
  Server policy is authoritative, and non-`ok` results must be respected.

## Implementation scope

The catalog is backend-discovered and includes common controls plus generic
Hamlib levels, functions, and parameters. Memory contents/records, vendor
extension invocation, typed parameter enums, some non-control rig operations,
external-controller revision tracking, and physical transmit authorization
and watchdog integration remain incomplete. The shadow station below can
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
replace `scenario_path` with the following field in the `shadow` block. Point
`modem_path` at the trusted local build of `linkwise-modemd` and use the pinned
profile returned by `python3 tools/fetch-modem-profile.py`.

```json
"virtual_bw500": {
  "modem_path": "/path/to/linkwise-modemd",
  "waveform_profile": "/path/to/bw500-level4.json",
  "local_call": "N0CALL"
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
