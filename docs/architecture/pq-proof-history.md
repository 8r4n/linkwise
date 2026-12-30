# Reading native chat proofs after key rotation

Use this procedure with the [experimental Linkwise chat profile](experimental-pq-chat.md).
It checks version 3 message and receipt signatures when either station
has changed its certificate. It requires a public archive made **before**
rotation and its complete SHA-256 digest from an independently protected
record. No archived key can authorize an active session through this command.

## Before retirement

Export from the receiving station while its profile is enrolled and
the current credentials and revocation list still pass validation. In
this example BB2BB received a signed line from AA1AA and saved it with
`/proof aa1aa-message.json`. Use `/receipt-proof` to save an acknowledgment.
Both proof files can reveal private message text, including a reply
that also carries an acknowledgment. Protect the files and the command
output accordingly.

In a private directory, with the experimental build on the path and
the recipient's station environment configured, run the following
commands. The shell's noclobber option protects existing archives.

~~~sh
umask 077
set -C
linkwise pki archive-chat BB2BB.json AA1AA > aa1aa-to-bb2bb.json &&
  sha256sum aa1aa-to-bb2bb.json
~~~

Check for successful completion. A failed shell redirection or command
can leave an empty or incomplete file. Record the full digest, station
pair, direction, enrollment generation and date in a separate authenticated
log. Keep the original bytes, including whitespace and final newline.
A checksum supplied alongside an untrusted archive provides no independent
authentication. Repeat for each peer, direction and certificate change.

The archive contains public material only. It identifies both endpoints,
so restrict access to protect their association. Version 1 names the
`p256_mlkem768_mldsa65` profile, `sender` and `recipient`. The
`authority_der`, `sender_der` and `recipient_der` fields are standard
Base64 encodings of the issuer and both signing certificates. The archive
limit is 65,536 bytes. Each detached proof is limited to 8,192 bytes.
Keep issuer records, signed revocation lists, key replacement and
compromise dates and any independently trusted time evidence separately.

## After retirement

On a verifier with the experimental build, set `ARCHIVE_SHA256` from
the protected record. Verification needs neither the old private keys
nor a station profile or a writable trust directory.

~~~sh
linkwise pki verify-chat-history aa1aa-to-bb2bb.json \
  "${ARCHIVE_SHA256:?use the independently recorded digest}" aa1aa-message.json
~~~

The verifier authenticates the exact archive bytes before parsing them.
It checks the ML-DSA-65 issuer self-signature, direct signatures on both
station certificates, distinct keys, signing roles and exact station
names. It checks the detached signature against the signed session ID,
sender role, both certificate fingerprints and the complete statement.
Reissuing a certificate with the same public key still changes its
fingerprint. The original archive is needed. Mismatch or malformed
input fails without printing verified text.

A successful result gives `trust` as `pinned_archive_only` and identifies
the archive and both leaf certificates by SHA-256. It reports
`historical_trust`, `signing_time` and `revocation` as `unknown`.
The proof lacks a trusted timestamp. The archive verifier intentionally
does not test present certificate validity or consult revocation lists.
A key stolen after retirement could also produce a signature. Establishing
historical trust requires separate review of the contemporaneous evidence.

A detached signature cannot establish a TLS negotiation, delivery, the
freshness of a replayed proof or human attention. Checking what a receipt
covers also requires the ordered signed messages for that direction and
session. Use `linkwise pki verify-chat FILE PROOF` for a check against
the current profile. It identifies earlier ECDSA proofs separately.
The `verify-chat-history` command never accepts those proofs, updates enrollment
or advances a revocation counter.

## Design comparison for BW500

**Calculated only.** Version 3 still signs every line separately.
The [earlier trace](../../lab-notes/2026-12-15-experimental-chat.md#separate-wire-measurement)
measured 3,493 framed bytes for one 24-byte message and 3,469 for a
standalone receipt. The following estimate compares consecutive 24-byte
lines in one direction. It excludes the handshake and replies. The
frame columns divide total bytes by the [level 4 BW500 capacity](../../rust/src/modem/data.rs)
of 43 payload bytes and round up. These are lower bounds at a fixed
level. Closing frames, turnarounds, retransmissions and negotiated
rates affect the actual burst count and elapsed time.

| Lines | Individual bytes | Batch bytes | Individual frames at least | Batch frames at least |
| ---: | ---: | ---: | ---: | ---: |
| 2 | 6,986 | 3,522 | 163 | 82 |
| 4 | 13,972 | 3,574 | 325 | 84 |
| 8 | 27,944 | 3,678 | 650 | 86 |

The hypothetical batch has a distinct protocol version and signature
domain. Its 49-byte header carries type B, first sequence, opposite
direction's cumulative acknowledgment and commitment. Append an
unsigned one-byte count from two to eight and, for each line, a two-byte
big-endian length followed by validated UTF-8. Cap this entire suffix
at 1,024 bytes. Sequences are consecutive, with no wrap. Sign the whole
record once, retaining the role, key and session bindings. The calculation
adds 3,309 signature bytes, five bytes of inner framing, four TLS
records with 22 bytes of overhead each and two outer fragments with
nine bytes of framing each. This gives 3,470 plus 26 bytes per line.

An implementation would have to validate the entire signed batch before
displaying a line or advancing an acknowledgment. Only the last sequence
would be eligible for a cumulative receipt committing to that full
signed batch. A proof for any one line would disclose every other line
in the batch. A disconnect could withhold all eight. No batch protocol
has been implemented, measured or approved. Keep per-line signatures
while [#140](https://github.com/8r4n/linkwise/issues/140) evaluates the
latency, privacy and recovery costs.
