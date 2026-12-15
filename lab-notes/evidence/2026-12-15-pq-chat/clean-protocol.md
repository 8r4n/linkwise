# Prospective clean BW500 cohort

Register before starting. The 20 planned calls alternate AA1AA on odd indices and BB2BB on even indices. Exclude previous calls, including the two independent isolated retests. Each attempt counts once with no retry or replacement. Any failed, interrupted, timed out or incomplete call counts against completion. Complete all 20 unless host safety prevents execution.

Use the pinned ARM64 debug builds, 500 Hz virtual modem, clean impairment schedule, negotiated tone and level 4 profiles, 48 kHz sample pacing and per-burst trace. Use isolated fresh credentials on each call. Run up to four simultaneous calls with at least seven seconds between consecutive starts. Reduce concurrency under high CPU load, persistent scheduling delay or memory pressure. Keep a 780-second outer limit per call. No change to the protocol or the clients' own deadlines.

A complete pass requires success of the full harness, including mutual authentication, three messages, three modem acknowledgments, live signed acknowledgment through message two, proof and bidirectional DATA checks. Report outcomes by initiating role, independent of count or timing in the other role. Measure connect-to-confirmation, queue-to-confirmation and connect-to-audit times only when the relevant events are present. Retain all failure phases, return codes and logged byte gaps. Record wall-clock timestamps and host samples. No path to station hardware or transmit capability is part of this bench.

A clean series means no deliberate waveform impairment. Shared-host variability can change the result. These observations alone cannot establish causality, statistical independence, station performance or release qualification.
