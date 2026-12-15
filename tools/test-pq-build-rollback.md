# Trust records across two Linkwise builds

[The build switch test](test-pq-build-rollback.py) runs two existing
strict chat executables against fresh disposable credentials. It checks
whether an earlier executable will honor the trust decisions saved by a
later executable. It never installs a package or changes a system service.

## Prepare the bench

Use a trusted Linux or macOS test account with private temporary storage,
an accurate clock, pseudoterminals and IPv4 loopback. Use Python 3.8 or
later with assertions enabled. The [separate station bench](test-pq-separated.md)
and [terminal test](test-pq-chat.md) describe the helper files and the
OpenSSL 3.5 fixture requirements. Keep those scripts alongside this one.

Obtain two reviewed executables supporting the same strict chat profile.
Use full paths. Identify each build by the SHA-256 of the executable
inside the package. If a loader script is needed, record its library
sources and check the target binary separately. The driver rejects two
paths to the same executable file. Two distinct launchers can still
invoke the same underlying binary.

From the repository root run

~~~sh
umask 077
python3 -B tools/test-pq-build-rollback.py \
  --previous /path/to/previous/linkwise \
  --current /path/to/candidate/linkwise \
  --openssl /path/to/openssl
~~~

No station account, modem or radio is needed. The script takes no
operator profiles. It creates a temporary home, private station folders
and test issuers. A normal or handled exit removes these files. Discard
the isolated environment after a forced interruption. It may contain
unprotected disposable keys or plaintext proof files.

## Expected behavior

1. Both clients must report encryption off by default and strict
   protection mandatory when selected. Enroll both stations with the
   earlier executable using manifests independently computed from the
   public fixture. Exchange signed text and receipts across builds in
   both directions. The saved trust record bytes must stay unchanged.
2. Replace the issuer and both station keys. Reject a skipped generation
   and a wrong approval digest, then advance both original stores using
   the candidate executable. Reopen the same records with each build.
   Reject the old profile, reenrollment and attempts to restore retired
   keys in the next generation.
3. Require a signature failure for the earlier message and receipt
   under the replacement identities. Check those same proofs with the
   pinned public archive. Historical trust, signing time and revocation
   must remain unknown.
4. Switch which station uses each build. Preserve both state directories.
   Check the strict launcher still rejects ordinary native chat. Repeat
   both calling directions and require four distinct session identifiers
   across the complete trial.
5. A separate fixture keeps a disposable issuer available to revoke a
   leaf. The newer build must persist the updated CRL number even when
   the certificate check fails. Restore only the earlier CRL. Both
   builds must reject it during startup checks and proposed rotation.

Expect four signed exchange PASS lines and a final PASS for the
persisted CRL checks. Any failed assertion, unexpected refusal reason or
subprocess timeout ends the trial with an error. The checks depend on
the current CLI diagnostics and enrollment format.

## Scope

The two builds run in fresh processes under one local account. The test
covers persisted policy with the trust records intact. It cannot detect
replacement of the whole disk or launcher by an administrator. It does
not cover an operating system package update, in-place upgrade of an
active session, modem timing, RF or independent review. Follow the
[enrollment and recovery guide](../docs/architecture/pq-enrollment.md)
for operator procedures. Never substitute these fixtures for approved
station credentials.
