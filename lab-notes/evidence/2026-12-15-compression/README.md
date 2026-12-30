# Independent message compression on Linkwise BW500

15 December 2026 UTC. Offline ARM64 Xavier. The baseline mirrors
[Linkwise's sender](https://github.com/8r4n/linkwise/blob/7d5bb215fcc8b4ae2178b1a078b9648f18985997/rust/src/chat_cli/native.rs#L143-L174)
and uses flate2 1.1.11 with miniz_oxide 0.9.1. Both runs used the
same Rust library artifacts as the local secure-transfer build.

## Question and method

Would a different per-line compressor reduce the payload of native
plaintext chat v2? We encoded 22 fixed UTF-8 samples. The two demo
lines were “Please repeat 3594.” and “Copied 3594. 73!”. The other
inputs were 12 short messages, four English passages of 163–561
bytes each and four deliberately repetitive strings of 70–1,024
bytes. All inputs are visible in compare.py.

Each codec starts fresh on every line. There is no shared message
history or user dictionary. The first three codecs use raw DEFLATE
at flate2 fast, level 6 and best respectively. The next two use
Brotli generic mode at quality 5 and 11 with window parameter 16.
The last two use standard Zstandard frames at levels 3 and 19.

The helper compresses and verifies every candidate, including short
lines for comparison. Selection keeps the original whenever the line
is 4 bytes or shorter or the result fails to shrink it. Each selected
payload incurs 21 bytes for the native header, then the decimal
length of the entire body and one space. Candidate alternatives
assume the same overhead. Only raw DEFLATE has a negotiated capability
in the current plaintext chat. Other codecs need an explicit extension
and receive-side resource limits.

## Recorded byte totals

| Group | Raw | DEFLATE 1 | DEFLATE 6 | DEFLATE 9 | Brotli 5 | Brotli 11 | Zstd 3 | Zstd 19 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Demo | 83 | 83 | 83 | 83 | 83 | 83 | 83 | 83 |
| Short | 595 | 587 | 587 | 587 | 592 | 595 | 595 | 595 |
| Prose | 1,404 | 938 | 930 | 930 | 903 | 760 | 990 | 978 |
| Repetition | 1,906 | 216 | 212 | 212 | 181 | 181 | 204 | 204 |
| All | 3,988 | 1,824 | 1,812 | 1,812 | 1,759 | 1,619 | 1,872 | 1,860 |

Every text length reproduced on the second run. Choosing the
smaller DEFLATE result from levels 1 and 6 with the same fallback
gives 1,808 bytes, saving 16 extra bytes and requiring two encodes.
Brotli 11 saved 205 bytes relative to fast DEFLATE on this corpus.
It saved nothing on either of the demo and short groups. Nearly half of
the raw total comes from the four contrived repetitive lines alone.
The two demo lines were originally exchanged inside encrypted chat.
Their 83-byte result models the same lines sent in plaintext mode.

## Signature check

Each run also generated eight fresh, independent ML-DSA-65 key pairs
with aws-lc-rs 1.19.0 and aws-lc-fips-sys 0.14.4. Each key signed
one demo line in isolation. The helper verified the signature and
checked that changing the first input byte invalidated it. Only
lengths are retained. No application key, session or certificate was
used. A signature is 3,309 bytes, in agreement with
[RFC 9881 Appendix B](https://www.rfc-editor.org/rfc/rfc9881.html#appendix-B).

These samples measure the signature alone, with no chat header. In
the first run the eight signatures occupied 26,472 bytes in binary.
Zstd 19 saved 19 bytes and every other codec saved zero. In the
second run Zstd 19 saved 10 and Brotli 11 saved two. Base64 increased
the eight signatures to 35,296 bytes in each run. A binary format
would avoid 8,824 bytes of encoding overhead before any additional
wrappers. A change to the signed envelope would require separate
versioning, interoperability and security review.

## Verify or repeat

Use Python 3.8 or newer with assertions enabled. From the repository
root, check the arithmetic for both runs. These commands only read the
recorded rows and require no codec libraries.

~~~bash
evidence="$PWD/lab-notes/evidence/2026-12-15-compression"
python3 -B "$evidence/verify.py" "$evidence"
python3 -B "$evidence/verify.py" "$evidence/repeat"
~~~

For a fresh measurement, first follow the
[disposable Rust build instructions](../../2026-12-15-post-quantum.md#reproduce-the-signature-check).
In the same Bash session at the repository root, use a Linux system
with trusted shared libraries named `libbrotlienc.so.1`,
`libbrotlidec.so.1` and `libzstd.so.1`. The recorded measurements used
Brotli 1.0.7 and Zstandard 1.4.4. The comparison loads these libraries
through Python ctypes and feeds fixed, synthetic inputs to the helper.

~~~bash
evidence="$PWD/lab-notes/evidence/2026-12-15-compression"
cp "$evidence/probe.rs" "$scratch/rust/examples/check_compression.rs"
cargo build --locked --offline --manifest-path "$scratch/rust/Cargo.toml" \
  --features secure-transfer --example check_compression
output=$(mktemp -d)
(
  cd "$output"
  python3 -B "$evidence/compare.py" "$CARGO_TARGET_DIR/debug/examples/check_compression" > results.txt
  python3 -B "$evidence/verify.py"
)
~~~

The helper takes up to 8,192 bytes on standard input and prints the
three raw DEFLATE lengths. The driver also invokes its `sign` mode,
which signs one sample with an ephemeral key and passes only the raw
signature to the driver. The driver writes per-sample `lengths.csv`
in a new directory. The redirected `results.txt` holds grouped totals.
Expect a PASS line from each verification. The driver checks codec
round trips, while the verifier checks saved counts and fallback
arithmetic. Versions can affect text sizes and new signatures can
produce different compression results. Keep the output for comparison
or remove the temporary directories after the run.

The mix deliberately includes four repetitive lines. No time, energy,
burst or file-transfer claims follow from these byte totals. A larger
representative corpus and matched virtual modem trials are needed
before adopting a new codec.
