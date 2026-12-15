# Compatibility checks on the Ubuntu ARM64 preview

15 December 2026 UTC · [Native chat #136](https://github.com/8r4n/linkwise/issues/136) · [Installed-build evidence #141](https://github.com/8r4n/linkwise/issues/141)

## Scope

The bench used the CLI and modem extracted from the same
[Ubuntu 24.04 ARM64 package](https://github.com/8r4n/linkwise/actions/runs/49468189521/artifacts/16845489988)
at [bc2c7cc](https://github.com/8r4n/linkwise/tree/bc2c7ccb9cc7de5e8309adac75c7027b945a1ca3).
The CLI reported `experimental_pq_chat=true`,
`strict_profile_requires_encryption=true` and `encryption_default=false`.
Each group used a fresh temporary home, a restricted environment with no
station profile and the unmodified Python tests from that revision.
Each interactive CLI ran in a pseudoterminal.

Short launchers selected the isolated Ubuntu 24.04 loader and libraries.
The hashes below identify the package executables themselves. The peer
test also prints the hashes of its command paths, which here refer to
the temporary launchers. The ARM64 host used Python 3.8.10. OpenSSL
1.1.1f generated disposable classical certificates for the regression
tests. Both virtual modems used BW500 over loopback. No station or radio
settings changed. No message or file left the host.

| Input | SHA-256 |
| --- | --- |
| `linkwise` | `9b47fdc3b05a98c099762748fac804bb8425867fb3ac3af28c80987979950cf9` |
| `linkwise-modemd` | `3f0b6d685e1a1450edc8abf83150b1d25388ffdaeb51eb7c1393cf228d7dfdd4` |
| Level 4 waveform profile | `7fe1eed44ca50f20cb7f64e1e70b9e21d8fe9c348a920609b9888bfdde82bb48` |

## Observed results

| Test | Outcome |
| --- | --- |
| VarAC text | The `--varac` terminal exchanged plaintext with a synthetic peer in both call directions. A 1,024-byte line arrived intact and the 1,025-byte draft stayed local. Cable loss discarded partial text and left pending delivery unconfirmed. |
| Native plaintext | Two clients used chat v2 without profiles. Replies, acknowledgments, reconnect with roles reversed and terminal restoration passed. |
| File consent | The `varac-v1` host profile carried the native file workflow. Rejection created no file. Approval delivered 2,240 exact bytes and a peer receipt. Text resumed and a subsequent cancellation reached the receiver. |
| Protected files in chat | The separate secure file mode delivered 544 exact bytes. Wrong pin and unexpected modem peer tests created no destination. Chat resumed after the rejected handoff. |
| Dedicated secure transfer | File and standard I/O each delivered the same 514 bytes. Both endpoints refused a wrong pin, wrong DNS name, untrusted issuer, oversized input and destination collision. No rejected transfer published new data. The existing collision target survived. |
| Winlink B2F | Two Linkwise mailboxes exchanged one message each. The entire B2F records and both 1,400-byte attachments matched. Each sender recorded confirmation and cleared its outbox. Both modems disconnected. |
| Signed mail | Local import and export retained the text and attachment. A modified signature, forced encrypted export of signed-only mail and a revoked signing certificate were rejected. |
| Classical chat | Signed and TLS-encrypted v2 sessions verified both reply and explicit receipts. Corrupt proofs, unsigned introductions and incompatible modes were rejected. A final multi-chunk encrypted text arrived without a peer receipt and the sender reported it as unconfirmed. |

The secure transfer tests reported the same payload SHA-256 digest for
the file and stream cases. The mail checks recorded separate attachment
digests in each direction.

| Payload | SHA-256 |
| --- | --- |
| Secure file and stream | `9282d676d1710366bad20218c54348eed46b704b5b284bd2573b8e1a520ecea4` |
| BENCH0 | `16204c9398c84b19b0d017616fb354db278fc7f81cf7e4dc422eae3ccd661b72` |
| BENCH1 | `7a696e90c8b93164618d275024654834030b6a2453729fbb0d674352b6d1ab83` |

## Reproduction

Use an isolated POSIX bench with assertions enabled, pseudoterminals,
OpenSSL on the path, no station credentials, and an empty temporary home.
Set `cli` and `modem` to the two executable paths and `profile` to the
Level 4 JSON from [the fixture preparation tool](../tools/fetch-modem-profile.py).
Run from the repository root.

~~~sh
python3 -B tools/test-varac-peer.py "$cli" "$modem" "$profile"
python3 -B tools/test-varac-chat.py "$cli" "$modem" "$profile"
python3 -B tools/test-varac-file-transfer.py "$cli" "$modem" "$profile" \
    --host-profile varac-v1 plain
python3 -B tools/test-varac-file-transfer.py "$cli" "$modem" "$profile" \
    secure pin unexpected-peer
python3 -B tools/test-secure-transfer.py "$cli" "$modem" "$profile" \
    file pin dns untrusted limit collision stdio
python3 -B tools/test-winlink-modem.py "$cli" "$modem" "$profile"
python3 -B tools/test-pki.py "$cli" "$modem" "$profile" --skip-chat
python3 -B tools/test-pki.py "$cli" "$modem" "$profile" --receipts-only
~~~

This covers the extracted pair on one architecture. It leaves stock
VarAC and Pat, external gateways, encrypted mail, SMTP and IMAP, native
installation and other platforms untested in this run. These results
do not extend the native post-quantum chat profile to any other protocol.
