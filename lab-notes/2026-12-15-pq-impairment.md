# 15 December 2026 UTC · Native chat impairment trials

[Timing #137](https://github.com/8r4n/linkwise/issues/137) ·
[Qualification #141](https://github.com/8r4n/linkwise/issues/141) ·
[Bench](../tools/test-pq-bw.md)

## Plan before starting the trials

Use two Linkwise terminals with disposable identities, negotiated modem
rates and paced 48 kHz virtual audio. Count every waveform burst, including
control bursts, from one separately at each transmitter. Use three
independent schedules, each starting from a new call.

| Schedule | Intervention |
| --- | --- |
| loss | Drop caller burst 5 after the pacing wait. |
| burst | Drop responder bursts 5 and 6 after their pacing waits. |
| pause | Hold caller burst 5 for another 2.0 seconds before relay. |

For this screening run, target one full recovery in one attempt per
schedule for each of BW500, BW2300 and BW2750. Alternate the caller for
the burst case. Require the specified intervention, strict verification
at both ends, three exact signed deliveries and the final receipt, all
within 900 seconds of connection request. Count a timeout or an aborted
session as a failure. Keep the existing application limits. This small
screen does not establish reliability or meet the separate repeated
clean-call gate.

The first responder erasure stopped every call before its next burst.
For a second, separately scored pair of erasures, move the intervention to
responder bursts 8 and 9 (`replies`). Plan one reversed call at each width,
with the same success criteria. This also exercises the DATA audit and
offline receipt export added after the initial screen. Keep the first
screen's failures.

## Equipment and scope

We used the [#144](https://github.com/8r4n/linkwise/pull/144) binaries
on Linux aarch64 with OpenSSL 3.5.10 generating fresh credentials on
each call. These were the pre-enrollment clients. The tests used the
bench from this branch in stages. The initial run recorded the burst
schedule and per-process memory. Diagnostic repeats added the DATA
proxies and receipt export. Both used the earlier disposable credential
generator, before the new enrollment step and CPU counters. The trials
shared the Xavier with each other and other builds. This can affect
modem timeouts. No radio, audio hardware or real credentials participated.

| Artifact | SHA-256 |
| --- | --- |
| Client | `23a16ee765d8de276ed8d9dc2009c821dc882e8bdc636b6341524f04445c48c2` |
| Virtual modem | `8af8afea327a405f468c525abb6ed16964fc956bbaa519d13eeed94643a724d6` |
| BW500 level 4 | `7fe1eed44ca50f20cb7f64e1e70b9e21d8fe9c348a920609b9888bfdde82bb48` |
| Tone profile | `af152ebf4648a7d4eb8da0e207d391f10c70808bd200cdf4d4c55b54bd5bc783` |

## Disconnects before verification

The first nine calls included five disconnects before verification.
All three `burst` cases ended before responder burst 6, so they
demonstrate failure after the first erasure only. The two instrumented
repeats below reproduced the failure with additional diagnostics. Each
client column and modem column gives the caller and responder Linux
RSS high-water marks in KiB at disconnect. Times are in seconds from
the connection request. Waveform includes the erased burst.

| Run | Hz | Schedule | Caller | Elapsed | Waveform | Bursts | Clients | Modems |
| --- | ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |
| Initial | 500 | burst | BB2BB | 22.878 | 11.205 | 9 | 16196/16136 | 10540/16752 |
| Initial | 2300 | burst | BB2BB | 22.334 | 11.301 | 9 | 16264/15936 | 20884/20316 |
| Initial | 2750 | burst | BB2BB | 22.132 | 11.301 | 9 | 16040/16160 | 20920/20368 |
| Initial | 2300 | loss | AA1AA | 24.226 | 12.667 | 10 | 16156/16040 | 20936/20324 |
| Initial | 2750 | loss | AA1AA | 24.360 | 12.667 | 10 | 16240/16072 | 21092/20360 |
| Repeat | 500 | burst | BB2BB | 23.562 | 11.205 | 9 | 16228/16076 | 10408/16688 |
| Repeat | 2300 | loss | AA1AA | 24.775 | 12.667 | 10 | 18348/16052 | 20920/20212 |

On both repeats the caller submitted 1,439 DATA bytes to its modem.
The responder submitted zero bytes. Neither modem delivered any DATA
to its local client. No chat text had been entered at that stage.
The BW500 virtual modem reported an unacknowledged delivery. The
BW2300 virtual modem reported that the peer did not grant the transmit
turn. These errors precede the 120-second application inactivity limit.

**Decision.** The screened configurations failed the recovery target.
Keep the application limits unchanged. Track the modem behavior in
[#145](https://github.com/8r4n/linkwise/issues/145). The results do
not support release qualification, a tail latency estimate or a change
to the trust policy.

## Calls reaching mutual verification

Four of the first nine calls reached mutual verification. These
milestones end when both terminals reported the strict profile. The
table does not count verification as a completed exchange. Follow-up
completion and later erasure results belong with the
[timing record](https://github.com/8r4n/linkwise/issues/137).

| Hz | Schedule | Caller | Verify seconds | Waveform seconds | Bursts | Clients KiB | Modems KiB |
| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |
| 500 | loss | AA1AA | 207.413 | 164.620 | 96 | 16236/16156 | 14280/16720 |
| 500 | pause | AA1AA | 205.571 | 163.468 | 95 | 16300/15776 | 14284/16732 |
| 2300 | pause | AA1AA | 132.077 | 112.471 | 69 | 16000/15712 | 23004/24824 |
| 2750 | pause | AA1AA | 140.862 | 115.103 | 73 | 15804/16176 | 27344/25700 |

The four verified calls all reached the final confirmation. The
first screen therefore completed four of nine calls across different
schedules. It does not estimate a population success rate.

| Hz | Schedule | Elapsed seconds | Waveform seconds | Bursts |
| ---: | --- | ---: | ---: | ---: |
| 500 | loss | 399.779 | 312.268 | 194 |
| 500 | pause | 408.002 | 305.864 | 187 |
| 2300 | pause | 225.657 | 186.558 | 120 |
| 2750 | pause | 230.503 | 185.517 | 119 |
