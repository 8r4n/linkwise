# VarAC as a local modem client · 14 December 2026

[Design proposal](../docs/architecture/application-compatibility.md) ·
[Milestone 1](https://github.com/8r4n/linkwise/milestone/1) ·
[Release checklist](https://github.com/8r4n/linkwise/issues/124)

## What the bench established

Two ARM64 Linkwise binaries reporting 0.1.0 and 0.1.1 ran separately
with a virtual BW500 waveform socket and a local controller. The controller
opened the command and DATA pair, submitted one request at a time and
checked each reply. The virtual peer stayed idle. Both builds gave the
same results. The test used no physical radio I/O and launched no stock
application. Build numbers alone do not identify the exact source revisions.

| Virtual host check | Result on both builds |
| --- | --- |
| Version query | `VERSION LINKWISE VIRTUAL BW500` |
| BW500, single configured callsign, listen off | Accepted |
| Chat enable, CQ listening, KISS carrier-detect override | Rejected |
| Configured callsign plus its companion address | Rejected |

The [current parser](../rust/src/api.rs) and
[session handler](../rust/src/bin/linkwise-modemd/virtual_host.rs)
are separate checks. A syntactically valid request can fail the
session’s identity, operating mode or state checks. In receive-only
mode, the [station](../rust/src/bin/linkwise-modemd/station.rs) reports
diagnostic JSON. That interface does not deliver connected application DATA.

The [earlier direct trial](https://github.com/8r4n/linkwise/blob/22d1561ea04d08fcb4e58ffba90497f022192dc5/docs/testing/varac-validation.md)
opened both sockets with experimental changes. Call initiation remained
unresolved in the stock control too. The
[mixed-peer trial](../docs/testing/varac-chat.md#observed-text-round-trip)
demonstrated two text round trips with the stock application attached to
its own modem. A further line released a queued reply. The far end’s
immediate disconnect and a fresh mixed-peer connection remain unverified.

## Separate receiver evidence

A private three-minute recording contains one level-5 BW500 DATA frame
at sample 3,237,792 in a mono 48 kHz stream. The same Linkwise decoder
recovered the same frame on replay. This is one reception. An independent
modem comparison and proof of an entire exchange remain open. No audio,
message body, operator identity or station credential is included here.

## Proposed next work

The [support review](https://github.com/8r4n/linkwise/issues/111) and
[existing client baseline](https://github.com/8r4n/linkwise/issues/112)
can proceed in parallel. A profile must leave other clients’ behavior
unchanged. The acceptance test switches application owners after a
failed transfer and checks for stale events, bytes and permissions.
Track direct client qualification separately from
[passive classification](https://github.com/8r4n/linkwise/issues/85)
and the [shared BW500 tests](https://github.com/8r4n/linkwise/issues/51).

The milestone records planned work. No compatibility feature, vendor
approval, application release or RF authorization follows from this entry.
