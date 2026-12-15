# Separate provisioning for two native chat clients

Use [test-pq-separated.py](test-pq-separated.py) to check independent
station keys, approval digests, trust stores and signed receipts in a
local two-terminal call. Run it on a trusted POSIX machine with disposable
credentials and a correct clock. The test never connects to a modem,
an audio device or a radio.

## Requirements

- Python 3.8+ with assertions enabled, a working pseudo-terminal system,
  IPv4 loopback sockets and private temporary storage. Keep the sibling
  [chat bench](test-pq-chat.md), its terminal driver and its dependencies
  in the same checkout. All Python imports use the standard library.
- OpenSSL with ML-DSA-65, seed-only PKCS#8 output, CSR signing and
  verification, and numbered CRLs. The tested command was OpenSSL 3.5.10.
  It runs separately from the clients using the default provider and an
  empty OpenSSL configuration.
- A trusted Linkwise CLI with the strict profile enabled, the enrollment
  commands and `pki capabilities`. Use an installed preview or follow the
  [bench build instructions](test-pq-chat.md). A second compatible CLI
  can be supplied for cross-build trials.

## Run

Run from the repository root. Substitute the local executable paths.

~~~sh
python3 -B tools/test-pq-separated.py \
  --cli /usr/bin/linkwise --openssl /opt/openssl/bin/openssl
~~~

Both terminals use the specified CLI. To test a different build at
BB2BB, append `--cli-b /path/to/other/linkwise`. Each build initiates one
call and answers one call. Record both binary hashes, the build revisions
and the OpenSSL version with the results. Never supply real station keys
or use this test as an enrollment service.

To exercise the native setup commands as well, add `--setup`. Both
executables must support `linkwise pki setup`. Omit this flag for older
builds. The setup trial needs a local filesystem with hard links and a
trusted temporary directory.

~~~sh
python3 -B tools/test-pq-separated.py --setup \
  --cli /usr/bin/linkwise --openssl /opt/openssl/bin/openssl
~~~

## Checks and expected results

1. AA1AA and BB2BB each generate an ML-DSA-65 key in their own directory
   and submit a public certificate signing request to a disposable issuer.
   Compare the public key of each issued certificate to the request.
   Copy only certificates and the numbered CRL into the public roster
   and the station directories. Remove the issuer directory before
   calculating approvals and launching clients.
2. Verify both certificate chains, hostnames and CRL with OpenSSL.
   Using the public roster and the fixed test policy, Python constructs
   the exact expected [manifest](../docs/architecture/pq-enrollment.md)
   bytes for each station, including the trailing newline and the
   SHA-256 of the signed CRL body. The small DER helper reads only
   sequence boundaries from the test issuer’s verified CRL. Both client
   manifests must match the independently constructed bytes.
3. Require encryption off by default and strict encryption available.
   Each station rejects the other station’s approval digest, stays
   unenrolled and then accepts its own digest. Require a successful
   restart and the specific unenrolled error with the wrong store.
4. Each direction uses two real client processes with different
   `HOME` and `LINKWISE_PQ_STATE` directories. The caller selects
   `--encrypt` and the responder selects only the strict profile. A
   local relay supplies modem control notices and transfers DATA. Require
   mutual verification, signed text and reply, a cumulative acknowledgment
   and a standalone receipt. Verify the exported statements with both
   Linkwise and OpenSSL. Change each proof’s session, signature, body,
   role and recipient in separate negative checks. Check both DATA
   streams for strict record boundaries and absence of the literal test
   strings. Require different session IDs for the two calls.

## Additional checks with `--setup`

A fresh pair of clients exercises the same independent approval and
proof checks, with one extra two-way call.

1. Check setup help, refusal of guided mode with input redirected, the
   in-memory demo and the unchanged plaintext default. Require an empty
   fixture directory after the demo.
2. Let Linkwise generate the station keys and CSRs. Remove the first CSR
   to simulate interruption. Require recovery with the same key, repeat
   both requests and check their reported digests against the files.
   OpenSSL verifies the requests and issues the public roster.
3. Refuse a peer certificate with a second hard link. Require a clean
   import and repeated import to print the independently computed
   manifest. Check inspection with and without a selected state path.
4. Refuse a truncated digest, a swapped approval, a conflicting
   `LINKWISE_PQ_STATE` and a state path equal to the credential directory.
   Require the new state directory to remain absent. Approve with the
   independently calculated digest, then repeat the check and enrollment.
   Require refusal to switch stores or silently regenerate a missing
   trust record. Restore the disposable record and check the profile.
5. Check setup output and non-key fixture files for private PEM markers
   and each generated station key’s first Base64 line. Require exactly
   the two expected station key files. Start the clients with separate
   state paths and verify encrypted text, reply and receipt as above.

Success prints four `PASS` lines, or six with `--setup`, and exits zero.
Any unexpected result, missing executable, timeout or disabled assertion
fails the run. Do not count an interrupted trial as a pass. On a normal
return or handled exception the harness removes its temporary directory.
A forced exit can leave plaintext disposable keys and proofs under
`lw-separate-*` in the temporary area. Protect that area and discard the affected
test directory before retrying.

## Limits

Both stations share one operating-system account on a single test host.
Directories and trust records are distinct, but the test provides no
account or hardware isolation. It simulates the approval channel from
a known public roster. Real stations must obtain a separately authenticated
approval. The test measures neither waveform timing nor RF performance.
The setup trial uses scriptable actions. It does not drive the interactive
wizard. Its leakage checks detect selected literal markers and do not
cover transformed data or memory. It cannot establish module validation
or independent security approval.
