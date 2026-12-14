# First BW500 host implementation · 14 December 2026

[Previous bench](2026-12-14-varac-backend.md) ·
[Design](../docs/architecture/application-compatibility.md) ·
[Profile and limits](../rust/docs/varac-backend.md) ·
[Release evidence](https://github.com/8r4n/linkwise/issues/124)

## Question

Can an application use different local command syntax and share the modem
with an existing client without receiving the previous owner's bytes?
We tested the local interface on Linux ARM64 with Rust 1.100.1, beginning
at commit `6056415044a0463daef9a051661065cff20177dd`. The BW500 level 4
fixture had SHA-256
`7fe1eed44ca50f20cb7f64e1e70b9e21d8fe9c348a920609b9888bfdde82bb48`.
The test stations used loopback waveforms. No change to the operating
receiver or RF transmission was needed.

## Bench evidence

| Test | Observation |
| --- | --- |
| Baseline | 156 library and 7 daemon tests passed on the base tree. Four tests require additional recordings or measurements and were ignored. The original modem passed the synthetic default host regression. |
| Command selection | The default endpoint still rejected the chat extensions. The experimental endpoint reported Linkwise identity, checked the configured callsign before enabling answers or dialing, and rejected unsupported services. |
| Managed sockets | A bad proof failed on the command port. The proper proof admitted command, DATA and waveform channels. Both profiles closed DATA and exited after command loss. Reusing a test port object for a new reservation did not carry over callsign acceptance. |
| Virtual handoff | Two persistent modem processes switched profile in opposite orders. A lost command socket and a lost DATA socket each interrupted a pending transfer. New sessions began with fresh settings. |
| Connected calls | Three calls in each direction completed on the identity-checked build. A second reply after idle needed no extra caller text. The receiver matched every byte in a 256-value record followed by another record. Both ends reported disconnect. |
| Other applications | Separate isolated trials passed with Pat 1.0.1 and the SMTP/IMAP test bridge. Native terminal chat and the original virtual waveform regression also ran on the baseline. |
| Configuration | Five offline checks covered omitted settings, an explicit BW500 station, receive diagnostics, an unsupported width and an unknown profile. The native audio feature compiled. No hardware path was exercised. |
| Queue races | Review identified two additional hazards. Independent attachment timers preserved a second endpoint's half when the first timed out. Cleanup discarded queued competing sockets on owner EOF and when waveform cancellation dropped the host task. The targeted tests passed. |

These are development checkpoints. The six-call and separate mail runs
above used the intermediate modem with SHA-256
`ff2daea174c8319c4fb39282925b2c1d2659c7f8d03f9643380ae02998a55c09`.
The queue fixes followed. CI runs the [synthetic regression](../tools/test-varac-backend.md)
on the submitted tree. No result here designates a release build.

## Passive evidence

A 14-second mono 48 kHz recording from an earlier reception contained a
level 5 frame at sample 192,000. Replaying it through the
[comparison tool](../rust/docs/varac-compare.md) matched the previous
Linkwise result at zero sample tolerance, including the payload digest.
There was one match, no conflicts and no ambiguous or one-sided events.
This was a repeat of one observation. The recording and normalized event
file stayed private.

The [KISS transport](../rust/docs/kiss.md) passed separate framing,
ownership and bounded-queue tests. Synthetic WAV checks verified the
private export. Generic payload recovery gives no evidence of addressed
application delivery.

## What remains open

The [milestone](https://github.com/8r4n/linkwise/milestone/1) tracks
authorization, stock client startup and peer qualification, radio policy,
CQ, live KISS and AX.25 services, independent decoder evidence, application
receipts, wider modes and packaging. The software checks above establish
neither an entire on-air exchange nor compatibility with unmodified VarAC.
