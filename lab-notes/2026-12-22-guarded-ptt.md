# 22 December 2026 · Guarded MCP transmit control

## Station decision

**Hold the Julian transmission.** The operator clarified that the wired
device is a manual switch to a dummy load. The earlier analyzer check
was visual. These observations supersede any interpretation that a
wired automatic cutoff, RF sensor interface or instrumented watchdog
trial was verified. No such interface was identified on the station.
The computer watchdog and radio USB codec cannot demonstrate RF release.

The earlier [19:07 UTC control](https://github.com/8r4n/linkwise/pull/187)
contained zero transmissions. It remains a background observation.
The follow-up requires MCP control. No new receiver slot was reserved,
no transmitter command was sent, and the 20 m watch continued.

## Implementation

The optional Linux backend requests PTT and an independent transmit
enable from a separate controller. It requires a short local window,
one permit, a durable restart lockout, fixed CAT readbacks and supervised
feedback. The host plays a single 5.376 s BW500 frame after PTT feedback.
An uninterrupted heartbeat cannot extend the controller's 6.2 s limit.
Release requires a valid PTT-off indication and 300 ms of RF quiet.
These are design targets. Raw CAT transmit remains disabled.

The [reference firmware and procedure](../tools/ptt-guard/README.md)
use an ATmega328P as a proposed controller. No board was installed or
flashed. Keep the commissioning profile absent until the hardware
meets the acceptance criteria.

## Evidence still needed

- [Issue 49](https://github.com/8r4n/linkwise/issues/49) covers the
  independent fail-off path, instrumented fault trials and local reset.
- [Issue 59](https://github.com/8r4n/linkwise/issues/59) covers conducted
  testing of the complete radio, audio, monitor and controller.
- [Issue 180](https://github.com/8r4n/linkwise/issues/180) covers the
  independent receiver timing bound and a fresh attended opportunity.
  An RF threshold indication cannot supply a time-referenced local decode.

## Offline results

The Linux ARM64 build with the guarded feature completed. The Rust
library suite passed 183 tests with four ignored. Seven new tests
use virtual time and a scripted controller. They exercise long and
short playback, missing feedback, invalid replies, stale authorization,
release during playback and RF stuck on after release. The separate
stdio bench simulator asserted and released once, rejected a replay
and closed the session.

The native C++ guard tests passed, including heartbeat loss, input
faults, loss of arm, missing RF, the hard limit through timer wrap and
post-stop quiet. AVR GCC built the reference controller for the
ATmega328P. No timing was measured on silicon. The guarded binary on
this host refused startup with no commissioned profile. This check
preceded device access. No RF release observation was generated.
