# Signed BW500 fragments for attended MCP checks

The detached experiment sends ten printable ASCII bytes over two Level 1
frames. Both halves are readable in the decoded payloads. Supply the
signature independently. A full experimental Level 3 layout also transports
the signature. The full layout and parity slots have only offline evidence.
This is a separate experiment from encrypted chat and qualified field tests.

## Wire format

Use the public [BW500 modem](../../rust/src/modem/bw500.rs) and
[waveform](../../rust/src/modem/waveform/bw500.rs), 500 Hz DATA,
control 153. Each decoded payload starts with the first two SHA-256 bytes
of the body followed by a two-byte unsigned big-endian slot number,
then one chunk. Data slots start at zero. Pad only the last chunk with
zero bytes. Counts and lengths are fixed by the selected layout.

| Layout | Body | Level | Chunk | Data | Optional repair |
| --- | --- | --- | --- | --- | --- |
| detached | Ten ASCII bytes, including spaces | 1 | 5 bytes | 0–1 | 2 |
| full | 00 0a hex, ten ASCII bytes, 3,309 signature bytes | 3 | 30 bytes | 0–110 | 111–122 |

The record always has the full layout's 3,321 bytes. ML-DSA-65 signs
exactly the ten text bytes, without a newline, prehash or context string.
Headers and padding are outside the signature. Repair slot number
D + j is the bytewise XOR of the data chunks with index modulo S equal
to j, for D data slots and S repair slots. S is one for detached and
twelve for full. The two-byte tag helps group packets. The receiver also
requires the full record digest and a pinned verification key.

Each local player submission has 258,048 mono 48 kHz PCM16 samples.
Level 1 uses all 5.376 seconds. Level 3 uses 235,520 samples followed by
22,528 silent samples. Two data slots require 10.752 seconds of playback.
The full layout needs 596.736 seconds before gaps or optional repair.
These durations exclude keying, release, operator review and identification.

## Offline use

Run from this directory on little-endian Linux with Python 3.8 or later,
a trusted OpenSSL 3.5 or newer with ML-DSA-65, and the Linkwise modem for
staging. Set OPENSSL and MODEM to absolute executable paths. Use a private
working directory outside the checkout. Obtain the SHA-256 of the exact
public PEM bytes independently from a trusted source. Use a single
SubjectPublicKeyInfo PEM key. The tool accepts no signing key.

```sh
umask 077
python3 fragment_transfer.py plan --mode detached --openssl "$OPENSSL" \
  --key "$DIR/public.pem" --key-sha256 "$PIN" \
  --message "$DIR/message.txt" --signature "$DIR/signature.bin"
```

The verified plan prints JSON with the record digest, four-digit hex tag
and slot numbers. Set RECORD and TAG to the returned values. Give the
receiver the digest, tag and public key through a trusted separate path.
For detached mode include the raw signature file. Never give the decoder
a text reference. The signature file may be downloaded ahead of time.
The verifier makes no network requests.

```sh
python3 fragment_transfer.py recover --mode detached --openssl "$OPENSSL" \
  --key "$DIR/public.pem" --key-sha256 "$PIN" --record-sha256 "$RECORD" \
  --signature "$DIR/signature.bin" --tag "$TAG" "$DIR"/capture-*.jsonl
```

Use one or more complete receive-pcm JSONL logs or a single-line JSON
array of decoded DATA frames. For full mode select full throughout and
omit --signature and --tag from recover only. Unrelated levels, controls
and tags are ignored. Matching duplicates are counted once. Conflicting
copies, inconsistent parity, bad padding, a different record or a failed
signature stop verification. Output has zero-based received, repaired and
request lists. Exit 0 prints verified text. Exit 2 reports insufficient
data and the minimum additional data slots to request assuming the existing
parity is valid. Include the original logs and any extra logs together
when retrying verification. Other errors reject the transfer. The tool
cannot prove when or where a frame was received. Pinning a disposable
test key gives no evidence of station identity or freshness.

## Select one slot

Start from the [operator-start comparison profile](PHONE.md) for the
40 m reception check. Use a new output directory for each attempt.

```sh
python3 fragment_transfer.py stage --mode detached --openssl "$OPENSSL" \
  --key "$DIR/public.pem" --key-sha256 "$PIN" --record-sha256 "$RECORD" \
  --message "$DIR/message.txt" --signature "$DIR/signature.bin" \
  --template "$DIR/template.json" --modem "$MODEM" --index 0 --out "$DIR/slot0"
```

Staging verifies the signature and creates attended.json, attended.wav
and attended-record.bin with a new frame ID and approval token. It never
installs files, opens the codec, arms the station or sends RF. The template
must already specify 7.096500 MHz USB, 7.098000 MHz center, nominal 40%
RF and 80% drive. The station still checks the baseline mixer and trips.
The control setting cannot establish watts.

For an authorized attended experiment the administrator installs the
reviewed trio together under /etc/linkwise using the existing root-owned
[station procedure](README.md). Include fragments.py with the supervisor.
The supervisor checks the trusted record against transfer_sha256,
recomputes the selected fragment_mode and fragment_index, reproduces the
entire WAV and decodes the scaled audio before accepting an operator
hold. The station trusts the administrator's approved record digest.
Signature verification runs at staging and reception.

Each data or repair slot requires separate authorization, a fresh live
capture, local channel clearance, a continuous operator hold, its own
MCP permit, verified return to receive and local review. There is no
automatic next slot, retry, acknowledgment or keying loop. A recovery
request from the decoder cannot arm a transmitter. Observe the station's
manual stop and identification procedures. A live experiment also needs
an appropriate operating basis and authorization for receiver use.

## Reproduce the software checks

Use a private scratch directory for temporary keys. Set FRAGMENT_OPENSSL
to the absolute OpenSSL executable. The signature test creates and
discards a disposable key inside a temporary directory. It exercises
the plan and recover commands and rejects a modified signature even
with a recomputed record digest.

```sh
FRAGMENT_OPENSSL="$OPENSSL" python3 -B -m unittest -v test_fragments
ATTENDED_TEST_BINARY="$MODEM" python3 -B -m unittest -v \
  test_attended.McpTests.test_rf40_detached_mcp \
  test_attended.McpTests.test_rf40_full_repair_mcp
```

The MCP tests require the attended Rust build, h11, a C compiler and
ALSA headers described in the station guide. They use simulated radio
readbacks and the virtual PCM implementation. No live device or
authorization files are needed. The transport-only tests cover all
100 placements of twelve adjacent data erasures, recovery after a
selective repeat, conflicting packets, padding and profile limits.
