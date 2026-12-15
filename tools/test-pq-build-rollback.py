#!/usr/bin/env python3
"""Test persisted strict chat policy across two builds. See test-pq-build-rollback.md."""

import argparse
import json
import os
from pathlib import Path
import runpy
import shutil
import tempfile

separate = runpy.run_path(str(Path(__file__).with_name("test-pq-separated.py")))
bench = separate["bench"]
CALLS = bench["CALLS"]
pki = bench["pki"]
digest = separate["fingerprint"]
refuse = separate["refuse"]


def candidate(source, generation, expected):
    """Set the generation in the profile and independently computed public manifest."""
    doc = json.loads(source.read_bytes())
    doc["trust_generation"] = generation
    source.write_text(json.dumps(doc))
    manifest = json.loads(expected)
    manifest["policy"]["generation"] = generation
    return (json.dumps(manifest, separators=(",", ":")) + "\n").encode("ascii")


def rotate(previous, current, profile, fresh, approvals, certs, issuer, old_approval):
    local = profile.stem
    peer = next(c for c in CALLS if c != local)
    state = profile.parent / "state" / profile.name
    doc = json.loads(profile.read_bytes())
    doc["signing"]["sha256"] = certs[local]
    doc["peers"][peer]["signing_sha256"] = certs[peer]
    doc["peer_authorities"][peer] = issuer
    fresh.write_text(json.dumps(doc))
    approved = candidate(fresh, 2, approvals[local])
    stale = profile.with_name("retired.json")
    shutil.copyfile(profile, stale)
    retired = candidate(stale, 3, old_approval)
    archive = profile.with_name("history.json")
    with separate["environment"](profile):
        baseline = state.read_bytes()
        archive.write_bytes(pki(previous, "archive-chat", profile, peer))
        proofs = [profile.with_suffix(f".{peer}.{kind}") for kind in ("message", "receipt")]
        for proof in proofs:
            report = json.loads(pki(current, "verify-chat", profile, proof))
            assert report["trust"] == "current_profile" and report["verified_sender"] == peer
        assert pki(current, "pq-manifest", fresh) == approved
        assert pki(current, "pq-manifest", stale) == retired
        refuse(b"strict chat rotation requires the next generation of this station",
               current, "pq-rotate", stale, digest(retired))
        refuse(b"strict chat enrollment fingerprint mismatch", current, "pq-rotate",
               fresh, digest(old_approval))
        assert state.read_bytes() == baseline
        pki(current, "pq-rotate", fresh, digest(approved))
        advanced = state.read_bytes()
        assert advanced != baseline
        for cli in (previous, current):
            pki(cli, "check", fresh)
            refuse(b"strict chat policy differs from the enrolled generation",
                   cli, "check", profile)
            refuse(b"station already enrolled, use pq-rotate",
                   cli, "pq-enroll", profile, digest(old_approval))
            assert pki(cli, "pq-manifest", stale) == retired
            refuse(b"strict chat retired key reuse or retirement limit reached",
                   cli, "pq-rotate", stale, digest(retired))
            for proof in proofs:
                refuse(b"strict chat signature verification failed", cli,
                       "verify-chat", fresh, proof)
                report = json.loads(pki(cli, "verify-chat-history", archive,
                                        digest(archive.read_bytes()), proof))
                assert report["verified_sender"] == peer and report["kind"] == proof.suffix[1:]
                assert report["trust"] == "pinned_archive_only"
                assert all(report[name] == "unknown" for name in
                           ("historical_trust", "signing_time", "revocation"))
            assert state.read_bytes() == advanced

    # Install fresh credentials at the original paths without touching the state directory.
    saved = profile.parent / "retired"
    saved.mkdir()
    for item in list(profile.parent.iterdir()):
        if item.is_file():
            item.rename(saved / item.name)
    for item in list(fresh.parent.iterdir()):
        if item.is_file():
            item.rename(profile.parent / item.name)
    assert state.read_bytes() == advanced


def mixed_pair(previous, current, root, binary):
    public = separate["issue"](root, binary)
    approvals, certs, issuer = separate["public_approvals"](binary, public)
    profiles = {}
    for local, peer in (CALLS, CALLS[::-1]):
        profile = separate["enroll"](previous, root, local, peer, approvals, certs, issuer)
        profiles[local] = profile
    sessions = set()

    def calls(clients):
        stations = {call: (cli, profiles[call]) for call, cli in zip(CALLS, clients)}
        states = [path.parent / "state" / path.name for path in profiles.values()]
        before = [state.read_bytes() for state in states]
        for direction in (CALLS, CALLS[::-1]):
            sessions.add(separate["exchange"](binary, stations, direction))
        assert [state.read_bytes() for state in states] == before

    calls((previous, current))
    replacement = root / "replacement"
    replacement.mkdir()
    public = separate["issue"](replacement, binary)
    new_approvals, certs, issuer = separate["public_approvals"](binary, public)
    for local, profile in profiles.items():
        rotate(previous, current, profile, replacement / local / profile.name,
               new_approvals, certs, issuer, approvals[local])
    print("PASS issuer rotation, prior policy and key reuse refused, archived proofs only",
          flush=True)
    profile = profiles[CALLS[0]]
    with separate["environment"](profile):
        for cli in (previous, current):
            bench["reject_options"](cli, profile.parent)
    print("PASS plain native startup blocked by the strict launcher on both builds", flush=True)
    calls((current, previous))
    assert len(sessions) == 4
    print("PASS both mixed calling directions before and after rotation, four sessions",
          flush=True)


def revoked(previous, current, root, binary):
    """Separate fixture with a disposable issuer available to publish a revocation."""
    folder = root / "revocation"
    bench["issue"](folder, binary)
    bench["enroll"](previous, folder)
    crl = folder / "ca.crl"
    old = crl.read_bytes()
    bench["openssl"](binary, folder, "ca", "-config", "ca.conf", "-revoke", CALLS[0] + ".pem")
    bench["openssl"](binary, folder, "ca", "-config", "ca.conf", "-gencrl", "-out", "fresh.crl")
    (folder / "fresh.crl").replace(crl)
    floors = {}
    for local in CALLS:
        profile = folder / (local + ".json")
        state = root / "state" / profile.name
        initial = state.read_bytes()
        pki(current, "check", profile, reject=True, reason=b"Revoked")
        floors[state] = state.read_bytes()
        assert floors[state] != initial

    # Restore only the obsolete CRL, never the anti-rollback records.
    crl.write_bytes(old)
    for state, floor in floors.items():
        profile = folder / state.name
        doc = json.loads(profile.read_bytes())
        doc["trust_generation"] = 2
        staged = folder / ("stale-" + profile.name)
        staged.write_text(json.dumps(doc))
        for cli in (previous, current):
            refuse(b"strict chat CRL rollback or conflicting version", cli, "check", profile)
            # The stale list is independently valid, so a candidate manifest is possible.
            refuse(b"strict chat CRL rollback during rotation",
                   cli, "pq-rotate", staged, bench["pin"](cli, staged))
            assert state.read_bytes() == floor
    print("PASS both builds enforced the persisted CRL floor on read and rotation", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", required=True, help="earlier strict chat binary")
    parser.add_argument("--current", required=True, help="candidate strict chat binary")
    parser.add_argument("--openssl", default="openssl", help="OpenSSL 3.5+ executable")
    args = parser.parse_args()
    if os.name != "posix" or not __debug__:
        parser.error("use a POSIX host with Python assertions enabled")

    def executable(name):
        path = shutil.which(name)
        if not path:
            parser.error(f"executable not found: {name}")
        return Path(path).absolute()

    previous, current, binary = map(executable, (args.previous, args.current, args.openssl))
    if previous.samefile(current):
        parser.error("select two distinct builds")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="lw-build-change-") as scratch:
        root = Path(scratch).resolve()
        os.environ["HOME"] = str(root)
        os.environ.pop("LINKWISE_PQ_STATE", None)
        for cli in (previous, current):
            caps = json.loads(pki(cli, "capabilities"))
            assert caps["encryption_default"] is False
            assert caps["experimental_pq_chat"] is True
            assert caps["strict_profile_requires_encryption"] is True
        mixed_pair(previous, current, root, binary)
        revoked(previous, current, root, binary)


if __name__ == "__main__":
    main()
