# Issue two disposable station certificates offline

This walkthrough sets up **AA1AA** and **BB2BB** for one day of
[experimental encrypted chat](encrypted-chat.md) on an isolated virtual
bench. Keep radio hardware disconnected. Each operator creates a private
key locally. A separate offline issuer signs the two certificate requests
and authenticates a different enrollment digest for each station.

Use these exact test names and generation 1. The approval helper below
assumes this two-station roster. This exercise does not establish a
production certificate authority or verify an operator’s real callsign.

| Role | Prerequisites |
| --- | --- |
| Each station | A trusted Linkwise build with `pki setup` and strict chat support. These examples use a Unix shell. |
| Offline issuer | An isolated Unix account, Bash, a trusted OpenSSL 3.5 executable with ML-DSA-65, Python 3.8 or later and a matching trusted Linkwise source checkout. |
| All three | Correct clocks, private local storage and a way to authenticate each other independently of the file transfer. |

Use fresh directories on an encrypted disposable volume. Keep keys away
from synchronization services and shell logs. Copy files as binary data
to preserve line endings. Stop on any error. In particular, never reset a
CA database, replace an existing station key or clear enrolled state to
retry a command.

## 1. Generate the requests at the stations

Run the following in a private shell at AA1AA. At BB2BB swap the values
of `call` and `peer`. Use a fresh home directory or choose unused absolute
paths under a trusted parent without symbolic links. Use a dedicated
account without an existing `LINKWISE_PQ_STATE` setting. Keep each
station’s shell open through step 5.

~~~sh
set -eu
umask 077
call=AA1AA
peer=BB2BB
dir="$HOME/$call-credentials"
state="$HOME/$call-state"
public="$HOME/$call-public"
linkwise pki capabilities
linkwise pki setup request "$call" "$dir"
~~~

Require `experimental_pq_chat` and `strict_profile_requires_encryption`
to be true and `encryption_default` to be false. Expect the request to
report `waiting_for_issuer`. Leave the unencrypted PKCS#8 file
`$dir/$call.key` on its own station. Transfer **only** `$dir/$call.csr`
to the issuer. Authenticate the callsign and the full `csr_sha256` value
over a different trusted channel, for example in person. This value
covers the exact request file. A valid request signature proves key
possession. The issuer still needs to check who submitted it.

## 2. Initialize the issuer once

On the offline issuer start Bash in the trusted repository root.
Set `ssl` to the absolute path of the OpenSSL 3.5 tool. Keep this shell
open through step 4. Use a fresh strong passphrase when prompted and
enter it directly at each OpenSSL prompt.

~~~bash
set -eu
umask 077
repo=$(pwd -P)
ssl=/opt/openssl/bin/openssl
export OPENSSL_CONF=/dev/null
"$ssl" version
issuer="$HOME/linkwise-disposable-issuer"
mkdir -m 700 "$issuer"
cd "$issuer"
mkdir certs public
touch index
printf '10\n' >serial
printf '10\n' >crlnumber
cat >ca.conf <<'EOF'
[ca]
default_ca = issuer
[req]
distinguished_name = names
[issuer]
database = index
new_certs_dir = certs
serial = serial
crlnumber = crlnumber
certificate = ca.pem
private_key = ca.key
default_md = default
default_days = 2
default_crl_days = 1
policy = names
copy_extensions = none
crl_extensions = revocations
[names]
commonName = supplied
[root]
basicConstraints = critical,CA:TRUE,pathlen:0
keyUsage = critical,keyCertSign,cRLSign
subjectKeyIdentifier = hash
[revocations]
authorityKeyIdentifier = keyid:always
EOF
"$ssl" genpkey -algorithm ML-DSA-65 -provparam ml-dsa.output_formats=seed-only \
    -aes-256-cbc -out ca.key
"$ssl" req -new -x509 -days 3 -key ca.key -config ca.conf \
    -subj '/CN=Linkwise disposable issuer' -extensions root -out ca.pem
~~~

The encrypted `ca.key`, issuance database, serial numbers and CRL counter
stay with the offline issuer. The root signs station certificates and
revocation lists directly.

## 3. Check both requests and issue the certificates

Place the two request files in the issuer directory as `AA1AA.csr` and
`BB2BB.csr`. At each prompt enter the corresponding station’s independently
authenticated request hash. Do not take this value from the same package
as the request. The checks run for both stations before signing starts.

~~~bash
for call in AA1AA BB2BB; do
    printf 'Enter the authenticated SHA-256 for %s.csr\n' "$call"
    read -r approved
    approved=$(printf '%s' "$approved" | tr -d ':' | tr 'A-F' 'a-f')
    actual=$("$ssl" dgst -sha256 -r "$call.csr")
    if [ "$approved" != "${actual%% *}" ]; then
        echo "Request hash mismatch for $call" >&2
        exit 1
    fi
    "$ssl" req -in "$call.csr" -verify -noout
    subject=$("$ssl" req -in "$call.csr" -noout -subject -nameopt RFC2253)
    test "$subject" = "subject=CN=$call"
    "$ssl" req -in "$call.csr" -noout -text >"$call.txt"
    grep -Eq '^[[:space:]]*Public Key Algorithm: ML-DSA-65$' "$call.txt"
    grep -Eq '^[[:space:]]*Signature Algorithm: ML-DSA-65$' "$call.txt"
    "$ssl" req -in "$call.csr" -noout -pubkey >"$call.request.pub"
done
~~~

Require two successful request signature checks. The issuer supplies the
DNS identity and key usage from its roster. No request extensions are
copied. Each issued public key must match the corresponding request.

~~~bash
for call in AA1AA BB2BB; do
    name=$(printf '%s' "$call" | tr 'A-Z' 'a-z')
    cat >"$call.conf" <<EOF
[leaf]
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature
subjectAltName = DNS:$name.radio.linkwise.invalid
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid:always
EOF
    "$ssl" ca -batch -notext -config ca.conf -extfile "$call.conf" \
        -extensions leaf -in "$call.csr" -out "$call.pem"
    "$ssl" x509 -in "$call.pem" -noout -pubkey >"$call.issued.pub"
    cmp "$call.request.pub" "$call.issued.pub"
done
"$ssl" ca -gencrl -config ca.conf -out ca.crl
cp ca.pem ca.crl AA1AA.pem BB2BB.pem public/
~~~

## 4. Calculate the two approvals from issuer records

Use the public files the issuer just created. This calls only the
[separate provisioning bench’s public roster helper](../../tools/test-pq-separated.md).
It verifies the CRL and certificate chains, checks both DNS names and
distinct keys, and constructs the expected manifest for each station.
Each hash covers the exact manifest bytes including the final newline.
No station-supplied profile, manifest or private key is needed.

~~~bash
python3 -IB - "$repo" "$ssl" "$issuer/public" <<'PY'
import hashlib
from pathlib import Path
import runpy
import sys

repo, openssl, public = map(Path, sys.argv[1:])
bench = runpy.run_path(str(repo / "tools/test-pq-separated.py"))
if not __debug__ or bench["CALLS"] != ("AA1AA", "BB2BB"):
    raise SystemExit("Expected the two-station bench with assertions enabled")
approvals, _, _ = bench["public_approvals"](openssl, public)
for call in ("AA1AA", "BB2BB"):
    print(call, hashlib.sha256(approvals[call]).hexdigest())
PY
~~~

Expect two different 64-digit hexadecimal digests. Keep each digest
with its station name in the issuer’s records. Send the four files from
`public/` to each station. Authenticate the correct **enrollment digest**
separately with each operator. This second digest covers the issuer,
both stations, the revocation list and the enrollment policy. The
request hash from step 3 cannot approve enrollment.

## 5. Enroll once at each station

At each station create the public input directory with
`mkdir -m 700 "$public"` and place the four files there. Check that the
station name, peer and generation are correct in the displayed manifest.

~~~sh
linkwise pki setup import "$call" "$dir" "$public" "$peer"
linkwise pki setup inspect "$dir/$call.json"
~~~

Read the station’s enrollment digest from the issuer’s independent
channel. A wrong digest must stop enrollment.

~~~sh
printf 'Enter the independent enrollment SHA-256 for %s\n' "$call"
read -r approved
linkwise pki setup enroll "$dir/$call.json" "$state" "$approved"
export LINKWISE_PQ_STATE="$state"
linkwise pki check "$dir/$call.json"
~~~

Keep this environment scoped to the strict bench. Use the same
`LINKWISE_PQ_STATE` on restart. Follow the
[virtual session instructions](encrypted-chat.md#run-an-attended-virtual-session)
only after both checks succeed. Installing or enrolling alone opens no
chat session.

The CRL expires after one day, the leaves after two days and the root
after three. Stop the trial before the first expiry. Retire the isolated
test environment and its disposable credentials together. For trust
changes or recovery consult the [enrollment guide](../architecture/pq-enrollment.md).
This initial issuance walkthrough cannot renew a deployment or recover
a compromised issuer.
