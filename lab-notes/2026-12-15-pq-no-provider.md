# Native chat with a missing provider

15 December 2026 UTC · [Strict chat #139](https://github.com/8r4n/linkwise/issues/139) · [Release evidence #141](https://github.com/8r4n/linkwise/issues/141)

## Software under test

The default Linkwise 0.1.1 source build has no PKI provider. On the
Linux ARM64 host, Cargo and rustc 1.100.1 built
[36faf57](https://github.com/8r4n/linkwise/commit/36faf57a010b733b4fab7d18d2075779d0c5428c)
offline with the locked dependencies, a clean target directory and
one build job. The debug build disabled debug symbols and incremental
compilation. The normal and build dependency tree contained no AWS-LC,
rustls or OpenSSL provider.

The positive control used the strict client extracted from the
[Ubuntu 24.04 ARM64 package](https://github.com/8r4n/linkwise/actions/runs/49468189521/artifacts/16845489988)
at [bc2c7cc](https://github.com/8r4n/linkwise/commit/bc2c7ccb9cc7de5e8309adac75c7027b945a1ca3)
with an isolated Ubuntu loader and libraries.

| Executable | SHA-256 |
| --- | --- |
| Default source build | `20884a22311007ddf7a3fdd8af9ac735744c3a291091bbdc72e7e6ca640b6061` |
| Strict package client | `9b47fdc3b05a98c099762748fac804bb8425867fb3ac3af28c80987979950cf9` |

The [test guide](../tools/test-pq-no-provider.md) describes the commands.
Python 3.8.10 launched two real terminals on loopback. OpenSSL 3.5.10
issued disposable ML-DSA-65 credentials. The host simulator carried
command and DATA streams without waveform processing, RF or a station
account.

## Results

Three consecutive runs passed between 11:38:25 and 11:38:47 UTC. Each
run issued new credentials and used new ports. The table gives bytes
per mixed call, identical across all three runs.

Both builds reported encryption off by default. Only the package client
reported strict chat available and mandatory for a selected strict profile.
Two ordinary clients exchanged a plaintext v2 message. Two strict clients
verified an encrypted exchange, reply receipt, explicit receipt and
offline proof checks using the same profiles as the negative controls.

For both enrolled callsigns the default executable rejected `pki check`.
It refused startup with `--pki FILE`, `--pki FILE --encrypt`, an
unaccompanied `--encrypt` and a plain invocation under the strict
launcher. All eight attempts per run exited without connecting to either
loopback listener.

| Caller | Listener | Caller DATA | Listener DATA |
| --- | --- | ---: | ---: |
| AA1AA, strict | BB2BB, ordinary | 1,439 bytes | 0 bytes |
| AA1AA, ordinary | BB2BB, strict | 17 bytes | 0 bytes |

The first caller sent a framed TLS ClientHello. The second sent a
v2 greeting. Both listeners rejected the opening record. Both terminals
returned to idle in each trial. The strict draft remained on its own
terminal and never appeared at the peer or in either DATA stream.
Neither side reported verified chat, plaintext readiness or a receipt.

## Limits

These results cover the default source build, a provider-enabled
control and one Linux ARM64 environment. They leave runtime loading
failure, a failed provider self-test, an older PKI-enabled build and
other operating systems outside this run. Independent review and
[release qualification](https://github.com/8r4n/linkwise/issues/136)
remain open.
