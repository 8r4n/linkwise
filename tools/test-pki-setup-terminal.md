# Guided PKI setup in a POSIX terminal

[The optional terminal trial](test-pki-setup-terminal.py) runs the bare
`linkwise pki setup` menu 39 times in real pseudo-terminals. It uses
disposable AA1AA and BB2BB identities, two temporary home directories
and an offline test issuer. It parses the launch examples without
executing them. Nothing connects to a modem, network or radio.

## Requirements

- A trusted POSIX development host with Python 3.8 or newer, assertions
  enabled, a working PTY subsystem, a correct clock and private temporary
  storage. Use a full checkout with the sibling
  [separate provisioning trial](test-pq-separated.md) and its helpers.
- Pexpect 4 is an optional development dependency. Install it in a
  virtual environment if needed. It is outside the Linkwise installer
  and the package smoke tests.
- A matching build of Linkwise with interactive PKI setup enabled and
  OpenSSL 3.5 or newer supporting ML-DSA-65 and numbered CRLs. Use
  trusted executable paths. The default OpenSSL provider must work
  with an empty configuration.

## Run

From the checkout root, substitute the executable paths for your host.
The first command is needed only if the active development environment
lacks Pexpect.

~~~sh
python3 -m pip install 'pexpect>=4.6,<5'
python3 -B tools/test-pki-setup-terminal.py \
  --cli /usr/bin/linkwise --openssl /opt/openssl/bin/openssl
~~~

## What to expect

1. Exercise blank input, quit, end of input, an invalid action and the
   local encrypted demo. Verify both home directories are still empty.
2. Use lowercase callsigns and accept the suggested directories, including
   spaces and an apostrophe. Cancel and retry requests. Verify the CSR
   fingerprints, unchanged keys and OpenSSL signatures. Derive approval
   digests independently using the test issuer’s public roster.
3. Cancel both imports. Complete enrollment for one station directly
   from import and return later through option 4 for the other. Verify
   blank and canceled approvals, a swapped digest, a truncated digest and
   a conflicting trust directory leave the station unenrolled. Compare
   the displayed manifests against the independently constructed bytes.
4. Run `pki check` for both stations. Parse the printed launch commands
   and check quoting, port bounds and duplicate-port rejection. Inspect
   both profiles with and without their setup markers. Require refusal
   of wrong or missing stores and a conflicting generation. Compare
   file hashes and modification times after restoring the fixtures.

A passing run exits zero and ends with `PASS 39 real PTY sessions` and
the CLI SHA-256. Each setup dialogue has a 20-second deadline. The
shared helpers allow 20 seconds per profile check and 30 seconds per
OpenSSL subprocess. A failed trial exits nonzero and reports the error
type and script line numbers while withholding terminal output. Changes
to English prompts can require corresponding test updates.

Temporary keys are unencrypted. The harness removes the fixture on
normal return and handled failure. After a forced exit, protect and
discard any leftover `lw-setup-terminal-*` directory. Never upload a
fixture or supply real station credentials. Checks for private PEM text
and a sample of each encoded key cover literal disclosure only. The
trial simulates independent approval on one account. For an encrypted
two-client call over loopback use the separate provisioning trial.
