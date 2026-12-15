# Native chat with separately provisioned stations

15 December 2026 UTC · [Release #136](https://github.com/8r4n/linkwise/issues/136) · [Enrollment #138](https://github.com/8r4n/linkwise/issues/138) · [Qualification #141](https://github.com/8r4n/linkwise/issues/141)

## Result

The two stations successfully authenticated with separate private keys
and persistent enrollment directories. Both clients agreed byte for
byte with manifests derived from a public roster using Python and
OpenSSL. Neither station accepted the other’s approval digest or
trust directory. Both directions exchanged and independently verified
two signed messages and a standalone receipt in every trial.

| Start, UTC | AA1AA client | BB2BB client | Calls passed | DATA bytes per call, caller / responder |
| --- | --- | --- | --- | --- |
| 11:24:01 | Ubuntu preview | Ubuntu preview | 2 of 2 | 13,972 / 10,377 |
| 11:24:15 | Ubuntu preview | Linux debug | 2 of 2 | 13,972 / 10,377 |

Each trial began with fresh credentials and reversed the initiating
station on the second call. The session identifiers differed within
each pair. Neither literal test message appeared on DATA. Both clients
reported encryption off by default. Each caller requested encryption
explicitly and each responder relied on the enrolled strict profile.
The exported message, reply and receipt passed Linkwise verification
and separate OpenSSL signature checks. The five modified versions of
each proof failed verification. Python optimization disabled the
assertions in a separate negative control, which exited with status 2
before provisioning.

## Reproduction

Run the [separate provisioning bench](../tools/test-pq-separated.md)
with Python 3.8.10 and OpenSSL 3.5.10. The Linux ARM64 bench used the
[extracted Ubuntu 24.04 package](https://github.com/8r4n/linkwise/actions/runs/49468189521/artifacts/16845489988)
from [bc2c7cc](https://github.com/8r4n/linkwise/commit/bc2c7ccb9cc7de5e8309adac75c7027b945a1ca3)
with an isolated loader and Ubuntu libraries as described in the
[earlier package check](2026-12-15-pq-cohort.md#separate-package-check).
The second trial specified the separate debug executable with `--cli-b`.

| Input | SHA-256 |
| --- | --- |
| Ubuntu ARM64 DEB | `7341a4361ace25ce6951a09be43cf1b59a3efe80a12a577e7574ec40791c5daa` |
| Extracted Linkwise 0.1.1 | `9b47fdc3b05a98c099762748fac804bb8425867fb3ac3af28c80987979950cf9` |
| Linux ARM64 debug CLI | `306b388eba5f4a37a45e74e17c0e6379ad253200711f69e69e69b8ccee92aa8d` |

## Limits and unresolved evidence

The issuer signed public requests. Each private key stayed in its
owner’s directory. The issuer directory was removed before the
approval checks and calls. Both stations still ran under one account
on one machine. This covers logically separate provisioning with a
simulated approval channel. Independent account isolation, authenticated
human approval and security sign-off remain open. The debug pairing
is supplemental. The relay used loopback sockets with simulated modem
notices. No installation, radio operation, waveform measurement or
compliance certification was part of this test.
