#!/usr/bin/env bash
set -euo pipefail

mkdir "$1"
(
  cd "$1"
  umask 077
  # The host config can already request CA extensions. Combining it with
  # -addext can duplicate basicConstraints and invalidate the test chain.
  printf '%s\n' '[req]' 'distinguished_name=dn' 'prompt=no' '[dn]' 'CN=localhost' > req.cnf
  openssl req -config req.cnf -x509 -newkey rsa:2048 -nodes -keyout ca.key -out ca.pem \
    -days 7 -subj '/CN=Linkwise Simulator Bench CA' \
    -addext 'subjectKeyIdentifier=hash' \
    -addext 'basicConstraints=critical,CA:TRUE' \
    -addext 'keyUsage=critical,keyCertSign,cRLSign'
  openssl req -config req.cnf -new -newkey rsa:2048 -nodes -keyout server.key \
    -out server.csr -subj '/CN=localhost'
  printf '%s\n' 'subjectAltName=DNS:localhost' 'extendedKeyUsage=serverAuth' \
    'basicConstraints=critical,CA:FALSE' 'authorityKeyIdentifier=keyid:always' \
    'subjectKeyIdentifier=hash' 'keyUsage=critical,digitalSignature,keyEncipherment' > server.ext
  openssl x509 -req -in server.csr -CA ca.pem -CAkey ca.key -CAcreateserial \
    -out server.pem -days 7 -extfile server.ext
)
openssl verify -x509_strict -purpose sslserver -verify_hostname localhost -CAfile "$1/ca.pem" "$1/server.pem"
