#!/usr/bin/env python3
"""Check two independently provisioned native chat clients. See test-pq-separated.md."""

import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
from unittest.mock import patch

bench = runpy.run_path(str(Path(__file__).with_name("test-pq-chat.py")))
CALLS = bench["CALLS"]
SUITE = "p256_mlkem768_mldsa65"
UNENROLLED = b"strict chat requires explicit pq-enroll"
LEAF = """[leaf]
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature
subjectAltName=DNS:{name}.radio.linkwise.invalid
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid:always
"""


def issue(root, binary):
    """Each key originates and stays at its owner. Copy only CSRs and public objects."""
    issuer = root / "issuer"
    issuer.mkdir()
    (issuer / "certs").mkdir()
    (issuer / "index").touch()
    for name in ("serial", "crlnumber"):
        (issuer / name).write_text("10\n")
    (issuer / "ca.conf").write_text(bench["CONF"])

    def ssl(directory, *args):
        return bench["openssl"](binary, directory, *args)

    def generate(directory, name):
        ssl(directory, "genpkey", "-algorithm", "ML-DSA-65", "-provparam",
            "ml-dsa.output_formats=seed-only", "-out", name + ".key")

    generate(issuer, "ca")
    ssl(issuer, "req", "-new", "-x509", "-days", "2", "-key", "ca.key", "-config", "ca.conf",
        "-subj", "/CN=Linkwise separate station trial", "-extensions", "root", "-out", "ca.pem")
    for call in CALLS:
        station = root / call
        station.mkdir()
        (station / "state").mkdir()
        generate(station, call)
        # No issuer configuration or key is needed at the station.
        ssl(station, "req", "-new", "-key", call + ".key", "-subj", "/CN=" + call,
            "-out", call + ".csr")
        shutil.copyfile(station / (call + ".csr"), issuer / (call + ".csr"))
        ssl(issuer, "req", "-verify", "-noout", "-in", call + ".csr")
        (issuer / "leaf.conf").write_text(LEAF.format(name=call.lower()))
        ssl(issuer, "ca", "-batch", "-notext", "-config", "ca.conf", "-extfile", "leaf.conf",
            "-extensions", "leaf", "-in", call + ".csr", "-out", call + ".pem")
        requested = ssl(issuer, "req", "-in", call + ".csr", "-pubkey", "-noout")
        issued = ssl(issuer, "x509", "-in", call + ".pem", "-pubkey", "-noout")
        assert requested == issued
    ssl(issuer, "ca", "-gencrl", "-config", "ca.conf", "-out", "ca.crl")
    public = root / "public"
    public.mkdir()
    for name in ("ca.crl", "ca.pem", *(call + ".pem" for call in CALLS)):
        shutil.copyfile(issuer / name, public / name)
        for call in CALLS:
            shutil.copyfile(public / name, root / call / name)
    # Require independent private files and take the issuer out of the trial.
    assert set(root.rglob("*.key")) == {issuer / "ca.key", *(root / c / (c + ".key") for c in CALLS)}
    shutil.rmtree(issuer)
    return public


def sequence(data):
    """Return a leading DER SEQUENCE's content offset and end. Input is generated here."""
    assert len(data) >= 2 and data[0] == 0x30
    size, offset = data[1], 2
    if size >= 128:
        count = size - 128
        assert 1 <= count <= 4 and len(data) >= count + 2
        offset += count
        size = int.from_bytes(data[2:offset], "big")
    assert size and offset + size <= len(data)
    return offset, offset + size


def fingerprint(data):
    return hashlib.sha256(data).hexdigest().upper()


def display(pin):
    return ":".join(pin[i:i + 2] for i in range(0, len(pin), 2))


def public_approvals(binary, public):
    """Compute both expected manifests without client output, profiles or private keys."""
    def ssl(*args, data=None):
        return bench["openssl"](binary, public, *args, data=data)

    ssl("crl", "-in", "ca.crl", "-CAfile", "ca.pem", "-verify", "-noout")
    crl = ssl("crl", "-in", "ca.crl", "-outform", "DER")
    start, end = sequence(crl)
    assert end == len(crl)
    _, length = sequence(crl[start:])
    tbs = fingerprint(crl[start:start + length])
    certs, keys = {}, {}
    for name in ("ca", *CALLS):
        pem = name + ".pem"
        if name != "ca":
            ssl("verify", "-check_ss_sig", "-crl_check", "-CAfile", "ca.pem",
                "-CRLfile", "ca.crl", "-verify_hostname", name.lower() + ".radio.linkwise.invalid",
                pem)
        certs[name] = fingerprint(ssl("x509", "-in", pem, "-outform", "DER"))
        spki = ssl("x509", "-in", pem, "-pubkey", "-noout")
        keys[name] = fingerprint(ssl("pkey", "-pubin", "-outform", "DER", data=spki))
    assert len(set(keys.values())) == 3
    approvals = {}
    for local, peer in (CALLS, CALLS[::-1]):
        policy = dict(format="linkwise/chat/3/enrollment/1/" + SUITE, generation=1,
                      station=local, issuer_spki_sha256=display(keys["ca"]),
                      issuer_cert_sha256=display(certs["ca"]),
                      local_cert_sha256=display(certs[local]),
                      peers_cert_sha256={peer: display(certs[peer])})
        manifest = dict(policy=policy, station_spki_sha256={c: display(keys[c]) for c in sorted(CALLS)},
                        crl_tbs_sha256=display(tbs))
        approvals[local] = (json.dumps(manifest, separators=(",", ":")) + "\n").encode("ascii")
    return approvals, certs, keys["ca"]


def environment(profile):
    # The CLI inherits these values when spawned. The relay does not start processes.
    return patch.dict(os.environ, HOME=str(profile.parent),
                      LINKWISE_PQ_STATE=str(profile.parent / "state"))


def refuse(reason, cli, *args):
    result = subprocess.run([cli, "pki", *args], capture_output=True, timeout=20)
    assert result.returncode == 1 and not result.stdout
    assert result.stderr.strip() == b"linkwise: " + reason, "unexpected rejection reason"


def enroll(cli, root, local, peer, approvals, certs, issuer):
    profile = root / local / (local + ".json")
    doc = dict(version=2, trust_generation=1, callsign=local, chat_key_exchange=SUITE,
               allow_chat_encryption=True, authorities=["ca.pem"], revocation_lists=["ca.crl"],
               signing=dict(certificate=local + ".pem", private_key=local + ".key", sha256=certs[local]),
               peer_authorities={peer: issuer},
               peers={peer: dict(signing_certificate=peer + ".pem", signing_sha256=certs[peer],
                                 require_encryption=True)})
    profile.write_text(json.dumps(doc))
    pki = bench["pki"]
    with environment(profile):
        capabilities = json.loads(pki(cli, "capabilities"))
        assert capabilities["experimental_pq_chat"] is True
        assert capabilities["strict_profile_requires_encryption"] is True
        assert capabilities["encryption_default"] is False
        assert pki(cli, "pq-manifest", profile) == approvals[local]
        refuse(b"strict chat enrollment fingerprint mismatch", cli, "pq-enroll",
               profile, fingerprint(approvals[peer]))
        refuse(UNENROLLED, cli, "check", profile)
        pki(cli, "pq-enroll", profile, fingerprint(approvals[local]))
        pki(cli, "check", profile)
    return profile


def exchange(binary, stations, calls):
    first, reply = "Separate origin 18763", "Separate reply 92057"
    with ExitStack() as stack:
        relay = bench["Loopback"](stack, calls, False)
        chat = bench["terminal_driver"]()
        terminals = []
        for index, call in enumerate(calls):
            cli, profile = stations[call]
            options = ["--pki", str(profile)]
            if index == 0:
                options.append("--encrypt")
            with environment(profile):
                terminals.append(chat(stack, cli, call, relay.ports[index], options))
        a, b = terminals

        def proof(index, text, commitment):
            cli, profile = stations[calls[index]]
            with environment(profile):
                return bench["proof"](cli, binary, terminals[index], profile, calls[1 - index],
                                      calls[0], text, commitment)

        b.enter("/listen on")
        b.expect("Listening enabled", seconds=10)
        a.enter("/connect " + calls[1])
        bench["ready"](a, b, calls)
        a.enter(first)
        a.expect("Modem acknowledged queued text #1", seconds=10)
        b.expect(f"<{calls[0]:9} |E> {first}", seconds=10)
        session, received = proof(1, first, bytes(32))
        b.enter(reply)
        b.expect("Modem acknowledged queued text #1", seconds=10)
        a.expect(f"<{calls[1]:9} |E> {reply}", seconds=10)
        a.expect("Peer received through #1", seconds=10)
        reply_session, answered = proof(0, reply, received)
        a.enter("/ack")
        a.expect("Receipt queued", seconds=10)
        b.expect("Peer received through #1", seconds=10)
        ack_session, _ = proof(1, None, answered)
        assert session == reply_session == ack_session
        bench["disconnect"](a, b, calls)
    for wire in relay.wire:
        bench["check_wire"](wire, (first, reply))
    print(f"PASS {calls[0]} to {calls[1]}, both messages and receipt verified, "
          f"DATA bytes {len(relay.wire[0])}/{len(relay.wire[1])}", flush=True)
    return session


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", required=True, help="strict Linkwise executable")
    parser.add_argument("--cli-b", help="optional second executable for BB2BB")
    parser.add_argument("--openssl", default="openssl", help="OpenSSL 3.5+ executable")
    args = parser.parse_args()
    if os.name != "posix" or not __debug__:
        parser.error("this test requires POSIX and enabled Python assertions")

    def executable(name):
        path = shutil.which(name)
        if not path:
            parser.error(f"executable not found: {name}")
        return Path(path).absolute()

    binary = executable(args.openssl)
    clients = [executable(args.cli), executable(args.cli_b or args.cli)]
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="lw-separate-") as scratch:
        root = Path(scratch).resolve()
        print(bench["openssl"](binary, root, "version").decode().strip(), flush=True)
        public = issue(root, binary)
        approvals, certs, issuer = public_approvals(binary, public)
        stations = {}
        for cli, (local, peer) in zip(clients, (CALLS, CALLS[::-1])):
            profile = enroll(cli, root, local, peer, approvals, certs, issuer)
            stations[local] = (cli, profile)
        for call, peer in (CALLS, CALLS[::-1]):
            cli, profile = stations[call]
            assert list((profile.parent / "state").glob("*.json")) == [
                profile.parent / "state" / (call + ".json")]
            with environment(stations[peer][1]):
                refuse(UNENROLLED, cli, "check", profile)
        print("PASS independent public manifests, swapped approval and wrong store refused", flush=True)
        first = exchange(binary, stations, CALLS)
        second = exchange(binary, stations, CALLS[::-1])
        assert first != second
        print("PASS separate state directories and distinct session IDs", flush=True)


if __name__ == "__main__":
    main()
