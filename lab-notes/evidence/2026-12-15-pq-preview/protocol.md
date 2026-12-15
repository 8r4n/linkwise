# Prospective clean BW500 cohort

Register before starting. The 20 planned calls alternate AA1AA on odd indices and BB2BB on even indices. Exclude previous calls, including the two independent isolated retests. Each attempt counts once with no retry or replacement. Any failed, interrupted, timed out or incomplete call counts against completion. Complete all 20 unless host safety prevents execution.

Use the extracted 0.1.1 Ubuntu ARM64 preview builds, 500 Hz virtual modem, clean impairment schedule, negotiated tone and level 4 profiles, 48 kHz sample pacing and per-burst trace. Use isolated fresh credentials on each call. Run up to four simultaneous calls with at least seven seconds between consecutive starts. Reduce concurrency under high CPU load, persistent scheduling delay or memory pressure. Keep a 780-second outer limit per call. No change to the protocol or the clients' own deadlines.

A complete pass requires success of the full harness, including mutual authentication, three messages, three modem acknowledgments, live signed acknowledgment through message two, proof and bidirectional DATA checks. Report outcomes by initiating role, independent of count or timing in the other role. Measure connect-to-confirmation, queue-to-confirmation and connect-to-audit times only when the relevant events are present. Retain all failure phases, return codes and logged byte gaps. Record wall-clock timestamps and host samples. No path to station hardware or transmit capability is part of this bench.

A clean series means no deliberate waveform impairment. Shared-host variability can change the result. These observations alone cannot establish causality, statistical independence, station performance or release qualification.

## Input identity

GitHub Actions artifact [16876911425](https://github.com/8r4n/linkwise/actions/runs/49532140956/artifacts/16876911425) from 20f07c890c9d53c8318067ec119d3b5b25351082. The test entry points are restricted launchers for an isolated Ubuntu 24.04 loader and libraries. The following hashes identify the downloaded archive, its payload, the actual binaries and the runtime used.

~~~text
1ac558fdd8c0c30536b3de63670d9fde8dbf78ebec01541c3898b38e174e6681  linkwise-ubuntu-arm64.zip
06a62c920ec7e55c7c0d5807a5a345d4d509287ec95039529a98fc9b0eee116a  linkwise-modem_0.1.1_arm64.deb
255a1c2470bbced7898dc3776e95aec107b3fa17ca188be2d360b9925a5237a9  stage/usr/bin/linkwise
6399c4094eace55a4dbaf9790859172309b8be2b0e387d37cdc734e4f9dc4463  stage/usr/bin/linkwise-modemd
bd29514c1b45cc29b152011dd7c504e00dce240c19e4dd120196053873af9180  ld-linux-aarch64.so.1
9afdc5d81e698fae93da3d7f244c248ea9850c88002c4041314d46d6f42eba33  libc.so.6
95b5daab3144ed65f3905b05c2dd4b51b4fb2ad0f41d73c0e74721b81468c535  libasound.so.2
2a417ca4e1da148b874d510c5356c2652eb934dd761a138454aefbeb61539fa2  libgcc_s.so.1
~~~
