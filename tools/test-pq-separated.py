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


def issue(root, binary, request=None):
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
        if request is None:
            station.mkdir()
            (station / "state").mkdir()
            generate(station, call)
            # No issuer configuration or key is needed at the station.
            ssl(station, "req", "-new", "-key", call + ".key", "-subj", "/CN=" + call,
                "-out", call + ".csr")
        else:
            request(call, station)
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
        if request is None:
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


def environment(profile, states=None):
    # The CLI inherits these values when spawned. The relay does not start processes.
    state = profile.parent / "state" if states is None else states[profile.stem]
    return patch.dict(os.environ, HOME=str(profile.parent), LINKWISE_PQ_STATE=str(state))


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


def exchange(binary, stations, calls, states=None):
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
            with environment(profile, states):
                terminals.append(chat(stack, cli, call, relay.ports[index], options))
        a, b = terminals

        def proof(index, text, commitment):
            cli, profile = stations[calls[index]]
            with environment(profile, states):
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


def setup_trial(cli, root, binary, cli_b=None):
    """Exercise native setup in a new scratch directory, without a selected store."""
    root.mkdir(mode=0o700)
    with patch.dict(os.environ, HOME=str(root)):
        os.environ.pop("LINKWISE_PQ_STATE", None)
        provision(dict(zip(CALLS, (cli, cli_b or cli))), root, binary)


def provision(clients, root, binary):
    # Keep command output out of assertion diagnostics, even on a secret leak.
    probes = {b"PRIVATE KEY"}

    def public_only(data):
        assert not any(fragment in data for fragment in probes), "private material disclosed"

    def setup(cli, *args, status=0, reason=None):
        proc = subprocess.run([cli, "pki", "setup", *args], cwd=root,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
        if args and args[0] == "request" and status == 0:
            key = (args[2] / (args[1] + ".key")).read_bytes()
            assert key.startswith(b"-----BEGIN PRIVATE KEY-----")
            probes.add(key.splitlines()[1])
        public_only(proc.stdout + proc.stderr)
        action = args[0] if args else "guided"
        assert proc.returncode == status, (action, "unexpected exit", proc.returncode)
        if status:
            assert not proc.stdout and proc.stderr, action
            assert reason is None or reason in proc.stderr, (action, "unexpected rejection")
        return proc.stdout

    for cli in set(clients.values()):
        assert b"setup enroll" in setup(cli, "--help")
        setup(cli, status=2, reason=b"terminal")
        demo = setup(cli, "demo")
        assert b"TLS 1.3 with P-256 + ML-KEM-768, ML-DSA-65" in demo
        assert b"Signed text and receipts verified both ways" in demo
        assert json.loads(bench["pki"](cli, "capabilities"))["encryption_default"] is False
    assert not list(root.iterdir())

    def request(call, station):
        key, csr = (station / (call + ext) for ext in (".key", ".csr"))
        args = clients[call], "request", call, station
        first = setup(*args)
        original = key.read_bytes()
        if call == CALLS[0]:
            # Simulate interruption between the two exclusive writes.
            csr.unlink()
            first = setup(*args)
        assert setup(*args) == first and key.read_bytes() == original
        report = json.loads(first)
        assert report["station"] == call and report["status"] == "waiting_for_issuer"
        assert report["csr_sha256"] == fingerprint(csr.read_bytes())
        public_only(csr.read_bytes())

    public = issue(root, binary, request)
    approvals, _, _ = public_approvals(binary, public)
    states = {c: root / (c + "-state") for c in CALLS}
    stations = {}
    for call, peer in (CALLS, CALLS[::-1]):
        cli, station, state = clients[call], root / call, states[call]
        profile = station / (call + ".json")
        manifest = approvals[call]
        pin = fingerprint(manifest)
        original = (station / (call + ".key")).read_bytes()
        args = cli, "import", call, station, public, peer
        alias = public / "alias"
        os.link(public / (peer + ".pem"), alias)
        setup(*args, status=1)
        assert not profile.exists()
        alias.unlink()
        assert setup(*args) == manifest
        assert setup(*args) == manifest  # Resuming must preserve identical bytes.
        assert (station / (call + ".key")).read_bytes() == original
        assert bench["pki"](cli, "pq-manifest", profile) == manifest
        for suffix, status in [((), "profile_valid"), ((state,), "approval_required")]:
            info = json.loads(setup(cli, "inspect", profile, *suffix))
            assert info["status"] == status and info["station"] == call
            assert info["manifest"] == json.loads(manifest) and info["manifest_sha256"] == pin
        setup(cli, "enroll", profile, station, pin, status=1, reason=b"separate")
        setup(cli, "enroll", profile, state, pin[:-1], status=2)
        setup(cli, "enroll", profile, state, fingerprint(approvals[peer]),
              status=1, reason=b"fingerprint mismatch")
        with patch.dict(os.environ, LINKWISE_PQ_STATE=str(states[peer])):
            setup(cli, "enroll", profile, state, pin, status=1, reason=b"LINKWISE_PQ_STATE")
        assert not state.exists(), "inspection or failed approval created trust state"
        args = cli, "enroll", profile, state, pin
        result = json.loads(setup(*args))
        assert result["status"] == "enrolled" and result["profile_check"] == "passed"
        assert "--encrypt" in result["launch"] and "LINKWISE_PQ_STATE" in result["launch"]
        record, = state.glob("*.json")
        saved = record.read_bytes()
        assert json.loads(setup(cli, "inspect", profile, state))["status"] == "already_enrolled"
        assert json.loads(setup(cli, "inspect", profile, str(state) + os.sep))["status"] == "already_enrolled"
        assert json.loads(setup(*args))["status"] == "already_enrolled"
        wrong = root / "wrong-state"
        setup(cli, "enroll", profile, wrong, pin, status=1, reason=b"recover")
        assert not wrong.exists()
        held = record.rename(state / "held")
        setup(*args, status=1, reason=b"recover")
        assert not record.exists(), "missing trust record was silently replaced"
        held.rename(record)
        assert record.read_bytes() == saved
        with environment(profile, states):
            bench["pki"](cli, "check", profile)
        stations[call] = cli, profile

    for file in root.rglob("*"):
        if file.is_file() and file.suffix != ".key":
            public_only(file.read_bytes())
    assert {p.relative_to(root) for p in root.rglob("*.key")} == {
        Path(c) / (c + ".key") for c in CALLS}
    print("PASS native setup demo, request recovery, exact imports, approvals and restart", flush=True)
    exchange(binary, stations, CALLS, states)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", required=True, help="strict Linkwise executable")
    parser.add_argument("--cli-b", help="optional second executable for BB2BB")
    parser.add_argument("--openssl", default="openssl", help="OpenSSL 3.5+ executable")
    parser.add_argument("--setup", action="store_true",
                        help="also provision two fresh stations with native pki setup")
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
        if args.setup:
            setup_trial(clients[0], root / "setup", binary, clients[1])


if __name__ == "__main__":
    main()
