# An experimental BW500 host for VarAC

Use `varac-v1` to exercise the Linkwise connected-chat interface with a
synthetic client. It changes how one local endpoint handles commands. It
keeps the same modem, link timing, buffer accounting and station checks.
Existing configurations select `linkwise-v1`.

**Direct use with stock VarAC is unqualified.** The
[VarAC terms, sections 3 and 6](https://www.varac-hamradio.com/varac-terms-of-use)
limit modem selection and protocol analysis. We have no confirmation of an
authorized Linkwise integration. Obtain it under
[issue 111](https://github.com/8r4n/linkwise/issues/111) before a direct
trial. Use public documentation and original test cases. Keep vendor
binaries, private recordings, message content and credentials out of CI.
A client requiring another modem's version string cannot use this profile.

## Try the virtual station

Use a trusted Linux or macOS bench, stable Rust, Python 3.8 or later and
the pinned BW500 fixture. Run these commands at the repository root.

~~~sh
cargo build --locked --manifest-path rust/Cargo.toml --bin linkwise-modemd
modem=rust/target/debug/linkwise-modemd
profile=$(python3 tools/fetch-modem-profile.py)
"$modem" --host-capabilities
python3 tools/test-varac-backend.py "$modem" "$profile" --cycles 3
~~~

The capability query opens no devices. Its JSON describes compiled options.
A station may narrow these by configuration, session admission, negotiated
mode and available services. A check of this output cannot grant transmit
permission. The [regression](../../tools/test-varac-backend.md) runs both
ends, checks exact bytes and switches owners without a radio. For manual
work with a virtual waveform peer, choose **one** layout.

~~~sh
# One pair on ports 8300 and 8301 with a virtual cable on 8302
"$modem" --serve-virtual-bw500 AA1AA "$profile" --host-profile varac-v1

# A default pair on 8300 and 8301 plus a second pair on 8400 and 8401
"$modem" --serve-virtual-bw500 AA1AA "$profile" --varac-ports 8400 8401
~~~

The first port in each pair is command and the second is binary DATA.
Use distinct, unused ports. Put the profile option before rate and port
arguments. Connect the waveform peer, then open both sockets of one pair
within five seconds of each other. A partial pair can queue up to 8 KiB.
In the dual layout only a complete pair wins. The other endpoint cannot
supply its missing half. A competing TCP connection may open and then close
without a reply.

Close both host sockets and the waveform peer at the end of a session.
Loss of either required socket retires the attachment. Reconnect the
waveform for the next session. Begin again with a fresh identity and
settings. Treat unconfirmed bytes as unresolved. Check the peer before
retrying any record that might already have arrived.

These legacy loopback ports carry no client credential. Isolate the bench
from other local processes that can connect to the same pair. For a
supervisor, `--serve-managed-virtual-bw500 AA1AA "$profile" --host-profile varac-v1`
reserves one pair and one waveform socket. Supply a fresh 32-byte secret
as 64 hex digits and LF on private stdin. Use that same prefix on all
three sockets from the JSON readiness record within one five-second
deadline. Never put it on a command line. A new child needs a new secret.
The managed station permits one call per admission.

## Command and event contract

Commands and replies end in CR. A command line over 512 bytes fails.
The parser accepts split and combined writes. A rejected command returns
`WRONG` and leaves accepted settings intact. Stop setup on an unexpected
reply. Disable listening or close the pair when abandoning setup.

| Request or event | Behavior in the experimental profile |
| --- | --- |
| `VERSION` | `VERSION LINKWISE VIRTUAL BW500 VARAC-V1` on the cable. Native audio omits `VIRTUAL`. The default profile omits ` VARAC-V1`. |
| `BW500` | Confirms the configured width. Changing width during an attachment is unsupported. |
| `MYCALL AA1AA` or `MYCALL AA1AA AA1AA-T` | The primary must match the configured station. The optional companion is a spelling accepted on this interface only. It adds no second identity or delivery route. |
| `CHAT ON` or `LISTEN ON` | Requires a successful `MYCALL` on this attachment. Arms the existing incoming connected-call listener while idle. This can generate reply audio. |
| `CHAT OFF` or `LISTEN OFF` | Disarms that listener while idle. It cannot cancel an established call. |
| `CONNECT AA1AA BB2BB` | Requires the selected local call and an available session. `OK` records acceptance. Wait for `CONNECTED` before sending DATA. |
| `IAMALIVE` | Periodic command-channel heartbeat every 60 seconds. |
| `CONNECTED caller called 500` | Link establishment completed. Send application records as opaque bytes over DATA. |
| `BUFFER n` | Modem queue accounting. A zero count alone cannot establish application receipt. |
| `DISCONNECT`, `ABORT` | Use the existing modem's orderly close or cancellation. Handle `DISCONNECTED` and socket loss separately. |
| `LISTEN CQ`, `IGNOREKISSDCD ON` | Unsupported. No discovery or live KISS service is advertised. |

These are Linkwise's experimental semantics. The historical startup
observations establish neither a complete command list nor the meaning
of every option in the current client. There is no synthesized BUSY
report, rig-control path or automatic frequency change.

## Station configuration and rollback

An audio-device build can read `"host_profile": "varac-v1"` in a
[station file](../../docs/man/linkwise-station.5) that already has explicit
`"bandwidth": 500` and a valid `bw500_profile`. Check it offline with
`linkwise-modemd --check-config station.json`. A receive-diagnostics
configuration or a wider mode rejects the profile. The Windows virtual
test service retains the default interface. Keep a separate test file
on Windows. The Winlink configuration wizard writes a new station file
with the default profile.

**Two-way native operation can produce audio and key a connected station.**
Use an isolated virtual bench for this trial. Callsign matching does not
authenticate the operator. The adapter supplies no CAT, PTT or frequency
authority. Keep a single controller for each device. To roll back, end
the attachment, remove the profile option or field and restart with the
original configuration. Preserve any pending delivery accounting.

## Compatibility matrix · revision 1, 14 December 2026

| Client and platform | Endpoint and mode | Evidence and decision |
| --- | --- | --- |
| Synthetic Python client, Linux ARM64 | Both v1 profiles, virtual HF BW500 | [Local trials](../../lab-notes/2026-12-14-varac-host.md). These test the command and DATA contract. |
| VarAC 16.1.8, Windows ARM64 guests | Earlier experimental host, HF BW500 | [Historical trial](https://github.com/8r4n/linkwise/blob/22d1561ea04d08fcb4e58ffba90497f022192dc5/docs/testing/varac-validation.md#varac-1618-startup-against-linkwise). Version acceptance and call initiation remain unresolved for the new profile. |
| [VarAC 17.1.9](https://www.varac-hamradio.com/varac-releases), Windows client | Local or supervised Linux ARM64 backend, HF BW500 | Target only. Supported integration, accepted identifier, startup and independent bidirectional peer tests remain open. No remote listener is provided. |
| Any VarAC client or platform | HF 2300/2750, FM, satellite | Outside this profile. No result inferred from Linkwise's other modes. |
| Passive decoder, saved WAV | [Comparison](varac-compare.md), [KISS data export](kiss.md) | Offline tools only. Neither proves stock UI, service delivery or decoder independence. |

The [architecture](../../docs/architecture/application-compatibility.md)
keeps application records, optional services and radio behavior separate.
Follow the [release checklist](https://github.com/8r4n/linkwise/issues/124)
for the outstanding client, station, service and platform evidence.
