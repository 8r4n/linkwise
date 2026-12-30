# One modem engine for multiple applications

**Proposed design · 14 December 2026**

[VarAC milestone](https://github.com/8r4n/linkwise/milestone/1) · [Release checklist](https://github.com/8r4n/linkwise/issues/124) · [Lab evidence](../../lab-notes/2026-12-14-varac-backend.md)

The [initial implementation](../../rust/docs/varac-backend.md) includes
the opt-in BW500 host and a virtual handoff test. The diagram below also
shows services that remain planned.

An operator should be able to close VarAC, open Pat or Winlink Express,
then return to VarAC without restarting the modem. A mail client must
never receive the previous chat’s bytes, status, settings or permission
to transmit. That handoff is the main test of this design.

## Separate the two links

The application talks to a local modem over TCP. The modem talks to a
peer over audio and radio. TCP ends at the local modem. The remote modem
has its own relationship with its application. Either side can use a
different local interface if both sides agree on the radio protocol and
their applications understand the exchanged data.

~~~mermaid
flowchart TB
    A["Stock VarAC"] --> V["VarAC host adapter"]
    B["Pat or Winlink Express"] --> D["Default host adapter"]
    C["Linkwise chat or mail"] --> D
    V --> G["Single session owner and station policy"]
    D --> G
    V --> K["Optional KISS frames"]
    K --> G
    G --> M["Shared link engine and audio"]
    M <-->|Radio link| P["Peer modem"]
    M -.->|Bounded receive events| O["Read-only observers"]
~~~

Arrows from clients show possible attachments. Only one client owns a
station session at a time. Replies and connected DATA travel in both
directions. The observer has no path back to the controls.

### How OSI helps

Use the [OSI reference model](https://www.itu.int/rec/T-REC-X.200-199407-I/en)
to assign responsibilities. The [Internet host model](https://www.rfc-editor.org/rfc/rfc1122#section-1.1.3)
groups several upper-layer responsibilities together. In particular, the
host command protocol runs above TCP. The presentation and session rows
below describe software responsibilities without requiring extra wire protocols.

| OSI layer | Local application to modem | Between radio endpoints |
| --- | --- | --- |
| 7 · Application | VarAC, mail clients and their modem command interfaces | Chat, mailbox or file semantics belong to the endpoints |
| 6 · Presentation | Each adapter parses its commands and formats replies | Application codecs own message lengths, tags and encodings |
| 5 · Session | Pair sockets, bind the owner, manage the attachment and release it | A radio call has a separate lifetime from a TCP attachment |
| 4 · Transport | TCP supplies ordered byte streams for commands, DATA and optional KISS | Direct modem operation requires no end-to-end TCP connection |
| 3 · Network | Local IP or an explicitly secured remote path | Direct point-to-point HF needs no IP route. Forwarding is a separate service |
| 2 · Data link | The operating system handles the local network | Frame integrity, acknowledgments, retries, duplicate suppression and turn-taking |
| 1 · Physical | The operating system handles the local interface | Audio samples, symbol timing, modulation and RF |

A successful socket write says the local stack accepted bytes. A radio
acknowledgment says the peer modem accepted a block. A peer display or
mailbox receipt provides separate application evidence. Keep all three
outcomes distinct in the UI, API and tests.

## Where a change belongs

| Change | Owner | Rule for other clients |
| --- | --- | --- |
| VarAC sends a new command or expects a different status string | Versioned host adapter | Keep the existing parser, reply and error in the default profile |
| An application encodes a typing indicator or B2F record | Application codec | Carry the exact byte sequence, including binary zeros |
| A beacon uses AX.25 KISS | Separate framed service | Never scan connected DATA for KISS delimiters |
| A radio peer needs different negotiated link behavior | Shared link engine with an explicit capability | Use the negotiated mode, never the local application name |
| An operator changes radio control policy | Single station owner | Evaluate the same authorization rules for every adapter |

For example, a supported VarAC profile can translate a CQ listening request
into a typed discovery operation. An unavailable discovery service returns
an explicit failure. The default profile retains its existing response to
the same input. Neither action enables answering calls or transmitting a
beacon. Those actions require their own policy decisions.

## Implementation boundary

1. **Select a profile explicitly.** Bind the revision to a configured
   endpoint and freeze it for the attachment. Retain the current default
   for old configurations. Refuse unknown revisions before taking the
   station. Keep modem identity accurate and advertise only capabilities
   supported by the profile, engine, station and operator permissions.
2. **Translate at the edge.** In [host.rs](../../rust/src/host.rs), the
   control stream currently creates the [command decoder](../../rust/src/api.rs).
   Introduce a profile there for parsing, replies and event formatting.
   Keep `ModemPort` as the inbound operation boundary. Move wire formatting
   out of the [virtual and native host implementation](../../rust/src/bin/linkwise-modemd/virtual_host.rs)
   as events become typed. Keep heartbeat timing and errors testable per profile.
3. **Keep the byte stream intact.** Use bounded queues and backpressure.
   TCP reads can split or combine records. Preserve the native
   [chat codec](../../rust/src/chat_cli/codec.rs) and
   [Winlink host session](../../rust/src/winlink/host_session.rs) at the
   application endpoints. A KISS parser gets a separate queue and endpoint.
   A slow passive consumer may lose observations with an explicit gap count.
   An active DATA consumer must either receive all accepted bytes in order
   or learn that the transfer failed.
4. **Admit one owner.** Reuse [socket pairing](../../rust/src/host/tcp.rs),
   [reservations](../../rust/src/host/reservation.rs) and the
   [session ledger](../../rust/src/host/session.rs). Bind optional channels
   to the same owner and generation. A profile selects syntax, never trust.
   A legacy client on loopback cannot prove identity by IP alone. Require
   an isolated endpoint or authenticated enclosing transport where pairing
   is ambiguous. Reject overlapping ownership across profiles.
5. **Release before reuse.** On required-channel loss, invalidate the
   generation, stop output, retire callbacks, account for pending bytes,
   clear settings and release the lease before admitting another owner.
   Preserve unresolved accounting without replay. Roll back by selecting
   the default profile for the next clean session. Preserve receive-only
   diagnostics even when a two-way profile is installed.

## Which result proves compatibility?

| Test | What it demonstrates |
| --- | --- |
| A synthetic host fixture drives Linkwise | The adapter handles the tested requests and returns the expected events |
| Two Linkwise applications exchange messages | A regression check for the shared engine and those clients |
| Linkwise chat contacts VarAC running its own stock modem | Peer interoperability for the recorded scenarios |
| An unmodified VarAC client uses Linkwise locally with an independent peer | Direct backend support for the tested version, functions and modes |
| Linkwise and a separate reference modem independently process the same lossless recording | Decoder agreement for that recording |

For the last test, split the samples once before listening filters or lossy
encoding. Preserve pre-roll, sample offsets, frequency and gaps. Feeding
Linkwise results into a different UI leaves only one decoder. Compare the
corresponding monitor or beacon output and allow an inconclusive result
when either receiver missed setup.

## Work sequence

| Stage | GitHub issues | Evidence to advance |
| --- | --- | --- |
| Establish scope and protect existing users | [111](https://github.com/8r4n/linkwise/issues/111), [112](https://github.com/8r4n/linkwise/issues/112) | Permitted interfaces, version matrix and default behavior fixtures |
| Separate adapters and ownership | [113](https://github.com/8r4n/linkwise/issues/113), [114](https://github.com/8r4n/linkwise/issues/114) | Default behavior unchanged, competing owners rejected, handoff clean |
| Qualify attachment, chat and station control | [115](https://github.com/8r4n/linkwise/issues/115), [116](https://github.com/8r4n/linkwise/issues/116), [117](https://github.com/8r4n/linkwise/issues/117) | Both call directions, idle reply, clean teardown and no unintended output |
| Test independent services | [118](https://github.com/8r4n/linkwise/issues/118), [119](https://github.com/8r4n/linkwise/issues/119), [120](https://github.com/8r4n/linkwise/issues/120), [121](https://github.com/8r4n/linkwise/issues/121) | Discovery, KISS, passive comparison and application receipts |
| Qualify deployment and claims | [122](https://github.com/8r4n/linkwise/issues/122), [123](https://github.com/8r4n/linkwise/issues/123), [124](https://github.com/8r4n/linkwise/issues/124) | Mode and platform results on one frozen build with regressions checked |

Begin with HF BW500. Record wider HF, FM and satellite results separately.
Use synthetic tests in CI. Before any direct stock-client qualification,
establish a supported route under [VarAC’s terms](https://www.varac-hamradio.com/varac-terms-of-use).
An unresolved prerequisite keeps that cell blocked. It does not prevent
the adapter separation or the default-client regression work.
