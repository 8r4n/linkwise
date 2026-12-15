#!/usr/bin/env python3
"""Offline native post-quantum chat qualification. See test-pq-chat.md."""

import argparse
import base64
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
import hashlib
import json
import os
from pathlib import Path
import runpy
import select
import shutil
import socket
import subprocess
import tempfile
import threading

if os.name == "posix":
    import pty

CALLS = ("AA1AA", "BB2BB")
GROUP = "p256_mlkem768_mldsa65"
PLAINTEXT = b"decline unsigned downgrade"
NOTICE = "Encryption enabled. TLS 1.3 with P-256 + ML-KEM-768, ML-DSA-65."
CONF = """[ca]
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
crl_extensions = revocations
[names]
commonName = supplied
[root]
basicConstraints = critical,CA:TRUE,pathlen:0
keyUsage = critical,keyCertSign,cRLSign
subjectKeyIdentifier = hash
[revocations]
authorityKeyIdentifier = keyid:always
"""


def openssl(binary, folder, *args, data=None):
    """Use the specified tool only for ephemeral credentials."""
    env = os.environ.copy()
    env["OPENSSL_CONF"] = os.devnull
    p = subprocess.run([binary, *args], input=data, cwd=folder, env=env, capture_output=True,
                       timeout=30)
    if p.returncode:
        raise RuntimeError(f"OpenSSL {args[0]} failed: " + p.stderr.decode(errors="replace")[:500])
    return p.stdout


def issue(folder, binary):
    """Create a private test CA and direct leaves in a new directory."""
    folder.mkdir(mode=0o700)
    (folder / "certs").mkdir()
    (folder / "index").touch()
    for name in ("serial", "crlnumber"):
        (folder / name).write_text("10\n")
    (folder / "ca.conf").write_text(CONF)

    def ssl(*args, **kwargs):
        return openssl(binary, folder, *args, **kwargs)

    print(ssl("version").decode().strip(), flush=True)
    for name in ("ca", *CALLS):
        ssl("genpkey", "-algorithm", "ML-DSA-65", "-provparam",
            "ml-dsa.output_formats=seed-only", "-out", name + ".key")
    ssl("req", "-new", "-x509", "-days", "2", "-key", "ca.key", "-config", "ca.conf",
        "-subj", "/CN=Linkwise disposable ML-DSA bench", "-extensions", "root", "-out", "ca.pem")
    ca_public = ssl("x509", "-in", "ca.pem", "-noout", "-pubkey")
    ca_pin = hashlib.sha256(ssl("pkey", "-pubin", "-outform", "DER", data=ca_public)).hexdigest()
    leaf = {}
    for call in CALLS:
        ssl("req", "-new", "-config", "ca.conf", "-key", call + ".key",
            "-subj", f"/CN={call}", "-out", call + ".csr")
        (folder / (call + ".conf")).write_text(
            "[leaf]\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"
            f"subjectAltName=DNS:{call.lower()}.radio.linkwise.invalid\n"
            "subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid:always\n")
        ssl("ca", "-batch", "-notext", "-config", "ca.conf", "-extfile", call + ".conf",
            "-extensions", "leaf", "-in", call + ".csr", "-out", call + ".pem")
        der = ssl("x509", "-in", call + ".pem", "-outform", "DER")
        leaf[call] = hashlib.sha256(der).hexdigest()
    ssl("ca", "-gencrl", "-config", "ca.conf", "-out", "ca.crl")
    for local, peer in (CALLS, CALLS[::-1]):
        ssl("verify", "-check_ss_sig", "-crl_check", "-CAfile", "ca.pem", "-CRLfile",
            "ca.crl", "-verify_hostname", local.lower() + ".radio.linkwise.invalid", local + ".pem")
        doc = dict(version=2, trust_generation=1, callsign=local, chat_key_exchange=GROUP, allow_chat_encryption=True,
                   signing=dict(certificate=local + ".pem", private_key=local + ".key",
                                sha256=leaf[local]),
                   authorities=["ca.pem"], peer_authorities={peer: ca_pin},
                   revocation_lists=["ca.crl"],
                   peers={peer: dict(signing_certificate=peer + ".pem",
                                     signing_sha256=leaf[peer], require_encryption=True)})
        (folder / (local + ".json")).write_text(json.dumps(doc, indent=2) + "\n")
    print("PASS generated ML-DSA-65 credentials, independent certificate and CRL checks", flush=True)


def pki(cli, *args, reject=False, reason=None):
    result = subprocess.run([cli, "pki", *args], capture_output=True, timeout=20)
    if reject:
        assert result.returncode == 1 and result.stderr and not result.stdout, (args, result)
        if reason is not None:
            assert reason in result.stderr, (args, reason, result.stderr)
    elif result.returncode:
        raise AssertionError((args, result.stderr))
    return result.stdout


def pin(cli, profile):
    """Simulate out-of-band provisioning only for disposable test credentials."""
    manifest = pki(cli, "pq-manifest", profile)
    doc = json.loads(manifest)
    assert doc["policy"]["station"] == json.loads(profile.read_bytes())["callsign"]
    assert set(doc["station_spki_sha256"]) == set(CALLS)
    assert len(manifest) < 65536 and b"private" not in manifest
    return hashlib.sha256(manifest).hexdigest()


def enroll(cli, folder):
    state = folder.parent / "state"
    state.mkdir(mode=0o700)
    os.environ["LINKWISE_PQ_STATE"] = str(state)
    for call in CALLS:
        profile = folder / (call + ".json")
        pki(cli, "check", profile, reject=True)
        pki(cli, "pq-enroll", profile, pin(cli, profile))


def dated_leaf(folder, binary, serial, start, end):
    """Reissue one existing signing key and update both ends' certificate pins."""
    station, peer = CALLS
    leaf = f"dated-{serial}.pem"
    openssl(binary, folder, "x509", "-req", "-in", station + ".csr", "-CA", "ca.pem",
            "-CAkey", "ca.key", "-set_serial", str(serial), "-not_before", start,
            "-not_after", end, "-extfile", station + ".conf", "-extensions", "leaf",
            "-out", leaf)
    # Only the independent fixture check skips time. Keep chain, CRL and SAN checks.
    openssl(binary, folder, "verify", "-no_check_time", "-CAfile", "ca.pem",
            "-crl_check", "-CRLfile", "ca.crl", "-verify_hostname",
            station.lower() + ".radio.linkwise.invalid", leaf)
    der = openssl(binary, folder, "x509", "-in", leaf, "-outform", "DER")
    digest = hashlib.sha256(der).hexdigest()
    profiles = []
    for call in (station, peer):
        doc = json.loads((folder / f"{call}.json").read_bytes())
        if call == station:
            doc["signing"].update(certificate=leaf, sha256=digest)
        else:
            doc["peers"][station].update(signing_certificate=leaf, signing_sha256=digest)
        path = folder / f"dated-{serial}-{call}.json"
        path.write_text(json.dumps(doc))
        profiles.append(path)
    return profiles


def certificate_dates(cli, folder, binary):
    for serial, start, end, reason in (
        (1001, "20200101000000Z", "20200102000000Z", b"CertExpired"),
        (1002, "20990101000000Z", "20990102000000Z", b"CertNotValidYet"),
    ):
        for profile in dated_leaf(folder, binary, serial, start, end):
            # Candidate validation ignores enrollment. An active check alone would
            # reject the changed pins before checking the dates.
            pki(cli, "pq-manifest", profile, reject=True, reason=reason)
            pki(cli, "check", profile, reject=True, reason=b"policy differs")
    for call in CALLS:
        pki(cli, "check", folder / f"{call}.json")
    print("PASS expired and future local and peer signing certificates refused", flush=True)


def live_expiry(cli, folder, binary):
    """Keep both enrollment records and every file fixed as the leaf expires."""
    now = datetime.now(timezone.utc)
    profiles = dated_leaf(folder, binary, 1003, now.strftime("%Y%m%d%H%M%SZ"),
                          (now + timedelta(seconds=20)).strftime("%Y%m%d%H%M%SZ"))
    with tempfile.TemporaryDirectory(dir=folder) as state, \
            patch.dict(os.environ, LINKWISE_PQ_STATE=state), ExitStack() as stack:
        for profile in profiles:
            pki(cli, "pq-enroll", profile, pin(cli, profile))
            pki(cli, "check", profile)
        a, b, _ = connect(stack, cli, CALLS, profiles)
        # Either endpoint can detect expiry first and disconnect both consoles.
        # rows() preserves the diagnostic that precedes the idle status bar.
        for station in (a, b):
            station.rows(" | idle | ")
        assert any(b"CertExpired" in station.output for station in (a, b)), \
            "session ended without a certificate expiry diagnostic"
        for station in (a, b):
            station.quit()
        for profile in profiles:
            pki(cli, "check", profile, reject=True, reason=b"CertExpired")
    print("PASS live leaf expiry closed the session and blocked both enrolled profiles",
          flush=True)


def check_profiles(cli, folder, binary):
    """Each rejection uses one change against an independently verified profile."""
    local, peer = CALLS
    for call in CALLS:
        ok = pki(cli, "check", folder / f"{call}.json")
        assert f"verified for {call}".encode() in ok
    source = folder / f"{local}.json"
    original = json.loads(source.read_bytes())
    wrong = "00" * 32

    def invalid(reason, path, value):
        profile = json.loads(source.read_bytes())
        target = profile
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
        candidate = folder / f"{reason}.json"
        candidate.write_text(json.dumps(profile))
        pki(cli, "check", candidate, reject=True)
        # Exercise validation independently of an already installed profile.
        pki(cli, "pq-manifest", candidate, reject=True)

    invalid("version", ["version"], 1)
    invalid("downgrade", ["chat_key_exchange"], "p256_mlkem768")
    invalid("encryption-off", ["allow_chat_encryption"], False)
    invalid("optional", ["peers", peer, "require_encryption"], False)
    invalid("ca-missing", ["peer_authorities"], {})
    invalid("ca-pin", ["peer_authorities", peer], wrong)
    invalid("leaf-pin", ["peers", peer, "signing_sha256"], wrong)
    invalid("local-pin", ["signing", "sha256"], wrong)
    invalid("private-key", ["signing", "private_key"], peer + ".key")
    # The provider can accept a valid DER prefix. Both CLI key loads must
    # reject extra bytes and multiple PKCS#8 objects before provider import.
    key_pem = (folder / (local + ".key")).read_bytes()
    der_key = base64.b64decode(b"".join(key_pem.splitlines()[1:-1]), validate=True)
    (folder / "suffix.key").write_bytes(b"-----BEGIN PRIVATE KEY-----\n"
                                        + base64.encodebytes(der_key + b"\0")
                                        + b"-----END PRIVATE KEY-----\n")
    (folder / "twice.key").write_bytes(key_pem + b"\n" + key_pem)
    invalid("trailing-der", ["signing", "private_key"], "suffix.key")
    invalid("multiple-keys", ["signing", "private_key"], "twice.key")
    invalid("identity", ["peers", peer],
            dict(signing_certificate=local + ".pem", signing_sha256=original["signing"]["sha256"],
                 require_encryption=True))
    # Alternate leaves have valid issuer signatures, matching SANs and pins.
    # Isolate the subject algorithm, key reuse and extended usage policies.
    openssl(binary, folder, "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256",
            "-out", "classic.key")
    extensions = (folder / (peer + ".conf")).read_text()
    for name, key in (("classic", "classic.key"), ("shared", local + ".key"),
                      ("ca-reuse", "ca.key"), ("email", peer + ".key")):
        extra = "extendedKeyUsage=emailProtection\n" if name == "email" else ""
        (folder / "alternate.conf").write_text(extensions + extra)
        leaf = name + ".pem"
        openssl(binary, folder, "req", "-new", "-config", "ca.conf", "-key", key,
                "-subj", f"/CN={name}", "-out", name + ".csr")
        openssl(binary, folder, "ca", "-batch", "-notext", "-config", "ca.conf", "-extfile",
                "alternate.conf", "-extensions", "leaf", "-in", name + ".csr", "-out", leaf)
        openssl(binary, folder, "verify", "-CAfile", "ca.pem", "-verify_hostname",
                peer.lower() + ".radio.linkwise.invalid", leaf)
        der = openssl(binary, folder, "x509", "-in", leaf, "-outform", "DER")
        invalid(name, ["peers", peer],
                dict(signing_certificate=leaf, signing_sha256=hashlib.sha256(der).hexdigest(),
                     require_encryption=True))
    openssl(binary, folder, "x509", "-in", "ca.pem", "-badsig", "-out", "bad-ca.pem")
    invalid("bad-ca-signature", ["authorities"], ["bad-ca.pem"])
    invalid("missing-crl", ["revocation_lists"], [])
    invalid("multiple-crls", ["revocation_lists"], ["ca.crl", "ca.crl"])
    openssl(binary, folder, "ca", "-gencrl", "-config", "ca.conf", "-out", "expired.crl",
            "-crl_lastupdate", "20200101000000Z", "-crl_nextupdate", "20200102000000Z")
    invalid("expired", ["revocation_lists"], ["expired.crl"])
    openssl(binary, folder, "ca", "-gencrl", "-config", "ca.conf", "-out", "future.crl",
            "-crl_lastupdate", "20990101000000Z", "-crl_nextupdate", "20990102000000Z")
    invalid("future", ["revocation_lists"], ["future.crl"])
    der = openssl(binary, folder, "crl", "-in", "ca.crl", "-outform", "DER")
    damaged = der[:-1] + bytes([der[-1] ^ 1])
    openssl(binary, folder, "crl", "-inform", "DER", "-out", "bad.crl", data=damaged)
    invalid("bad-signature", ["revocation_lists"], ["bad.crl"])
    print("PASS PKI checks, rejected policy changes, mismatched credentials and invalid CRLs",
          flush=True)


class Loopback:
    """A two-port host per terminal. Only the host notices are simulated."""

    def __init__(self, stack, calls, downgrade):
        self.calls = calls
        self.downgrade = downgrade
        self.inject = threading.Event()
        self.cut = None
        self.sockets = {}
        self.ports = [[], []]
        self.done = threading.Event()
        self.error = None
        self.command = [bytearray(), bytearray()]
        self.wire = [bytearray(), bytearray()]
        self.connected = False
        for index in range(2):
            for kind in ("command", "data"):
                server = stack.enter_context(socket.socket())
                server.bind(("127.0.0.1", 0))
                server.listen(1)
                self.ports[index].append(server.getsockname()[1])
                self.sockets[server] = (index, kind)
        self.worker = threading.Thread(target=self.serve, daemon=True)
        stack.callback(self.close)
        self.worker.start()

    def close(self):
        self.done.set()
        self.worker.join(timeout=5)
        assert not self.worker.is_alive(), "loopback worker stalled"
        if self.error:
            raise self.error

    def serve(self):
        try:
            with ExitStack() as stack:
                endpoints = {}
                while not self.done.is_set():
                    # Windows rejects select() with no sockets after both exits.
                    if not self.sockets:
                        return
                    ready, _, _ = select.select(list(self.sockets), [], [], 0.1)
                    for sock in ready:
                        key = self.sockets[sock]
                        index, kind = key
                        if key not in endpoints:
                            client = stack.enter_context(sock.accept()[0])
                            client.settimeout(2)
                            endpoints[key] = client
                            self.sockets[client] = self.sockets.pop(sock)
                            continue
                        data = sock.recv(4096)
                        if not data:
                            del self.sockets[sock]
                            continue
                        if kind == "command":
                            self.command[index].extend(data)
                            while b"\r" in self.command[index]:
                                line, _, self.command[index] = self.command[index].partition(b"\r")
                                self.respond(endpoints, index, line.decode("ascii"))
                        else:
                            destination = endpoints[1 - index, "data"]
                            if index == 0 and self.cut is not None:
                                withheld = self.interrupt_line(endpoints, destination, data)
                                if withheld:
                                    continue
                            elif self.downgrade and index == 0:
                                if not self.wire[index]:
                                    assert self.inject.wait(15), "draft never entered"
                                    destination.sendall(f"{len(PLAINTEXT)} ".encode() + PLAINTEXT)
                            else:
                                destination.sendall(data)
                            self.wire[index].extend(data)
                            assert len(self.wire[index]) < 262144, "excessive test DATA"
                            endpoints[index, "command"].sendall(
                                f"BUFFER {len(data)}\rBUFFER 0\r".encode())
        except Exception as exc:
            self.error = exc

    def interrupt_line(self, endpoints, destination, data):
        # A full first fragment is 2304 TLS bytes plus tag and length prefix.
        # BUFFER 0 allows the client to submit the next fragment separately.
        if len(self.wire[0]) < self.cut:
            assert len(self.wire[0]) + len(data) <= self.cut
            destination.sendall(data)
            return False
        self.wire[0].extend(data)
        assert len(self.wire[0]) - self.cut <= 2313
        prefix, space, body = self.wire[0][self.cut:].partition(b" ")
        if space and len(body) >= int(prefix):
            assert len(body) == int(prefix) and body.startswith(b"\x00LW3")
            self.cut = None
            self.connected = False
            for index in (1, 0):
                endpoints[index, "command"].sendall(b"DISCONNECTED\r")
        return True

    def respond(self, endpoints, index, line):
        endpoints[index, "command"].sendall(b"OK\r")
        if line == "CONNECT " + " ".join(self.calls):
            self.connected = True
            notice = f"CONNECTED {self.calls[0]} {self.calls[1]} 500\r".encode()
        elif line in ("ABORT", "DISCONNECT") and self.connected:
            self.connected = False
            notice = b"DISCONNECTED\r"
        else:
            assert line in ("P2P SESSION", "BW500", "LISTEN OFF", "LISTEN ON", "ABORT",
                            "DISCONNECT", "MYCALL " + self.calls[index]), line
            return
        for endpoint in (1, 0):
            endpoints[endpoint, "command"].sendall(notice)


def terminal_driver():
    script = "test-pq-console.py" if os.name == "nt" else "test-varac-chat.py"
    return runpy.run_path(str(Path(__file__).with_name(script)))["Chat"]


def dial(stack, cli, calls, profiles, downgrade=False):
    relay = Loopback(stack, calls, downgrade)
    Chat = terminal_driver()
    # Deliberately omit --encrypt. Strict policy alone must require the secure channel.
    a, b = [Chat(stack, cli, call, relay.ports[i], ["--pki", str(profiles[i])])
            for i, call in enumerate(calls)]
    b.enter("/listen on")
    b.expect("Listening enabled", seconds=10)
    a.enter(f"/connect {calls[1]}")
    return a, b, relay


def connect(stack, cli, calls, profiles):
    a, b, relay = dial(stack, cli, calls, profiles)
    ready(a, b, calls)
    return a, b, relay


def ready(a, b, calls):
    for index, station in enumerate((a, b)):
        peer = calls[1 - index]
        station.expect(f"Verified peer: {peer}", seconds=20)
        station.expect(NOTICE, seconds=20)
        listen = "on" if index else "off"
        station.expect(f"connected {peer} | listen {listen} | verified, encrypted", seconds=20)


def disconnect(a, b, calls):
    a.enter("/disconnect")
    a.expect(f"{calls[1]} left the chat", seconds=10)
    b.expect(f"{calls[0]} disconnected", seconds=10)
    a.quit()
    b.quit()


def flip(encoded, offset=-1):
    value = bytearray(base64.b64decode(encoded, validate=True))
    value[offset] ^= 1
    return base64.b64encode(value).decode("ascii")


def check_statement(binary, profile, evidence, sender, text, commitment):
    """Reconstruct the exact signed bytes outside Linkwise and verify via OpenSSL."""
    session = base64.b64decode(evidence["session"], validate=True)
    assert len(session) == 32
    record = base64.b64decode(evidence["record"], validate=True)
    body, signature = record[:-3309], record[-3309:]
    message = text is not None
    assert body == (
        (b"M" if message else b"R")
        + int(message).to_bytes(8, "big")
        + int(commitment != bytes(32)).to_bytes(8, "big")
        + commitment + (text or "").encode()
    )
    config = json.loads(profile.read_bytes())
    payload = (b"linkwise-chat/3\0TLS13-P256MLKEM768-AES256GCM-SHA384-MLDSA65\0"
               + session + bytes([evidence["sender_is_caller"]])
               + bytes.fromhex(config["peers"][sender]["signing_sha256"])
               + bytes.fromhex(config["signing"]["sha256"]) + body)
    kind = b"message" if message else b"receipt"
    fields = (b"linkwise/chat/" + kind + b"/3", sender.encode(), profile.stem.encode(), payload)
    signed = b"LINKWISE-PKI\0" + b"".join(len(f).to_bytes(8, "big") + f for f in fields)
    (profile.parent / "input.bin").write_bytes(signed)
    (profile.parent / "input.sig").write_bytes(signature)
    openssl(binary, profile.parent, "pkeyutl", "-verify", "-certin", "-inkey", sender + ".pem",
            "-rawin", "-in", "input.bin", "-sigfile", "input.sig")
    # Each station sends exactly one text. The initial chain head is all zeroes.
    return hashlib.sha256(b"linkwise/chat/accepted/3\0" + bytes(32) + record).digest()


def proof(cli, binary, recipient, profile, sender, caller, text, commitment):
    kind = "message" if text else "receipt"
    command = "/proof" if text else "/receipt-proof"
    dest = profile.with_suffix(f".{caller}.{kind}")
    recipient.enter(f"{command} {dest}")
    recipient.expect(f"Saved signed {kind}", seconds=10)
    verified = json.loads(pki(cli, "verify-chat", profile, dest))
    assert verified["verified_sender"] == sender and verified["recipient"] == profile.stem
    assert verified["version"] == 3 and verified["profile"] == GROUP and verified["kind"] == kind
    assert verified["trust"] == "current_profile"
    assert verified["signature_algorithm"] == "ML-DSA-65"
    assert verified["sender_is_caller"] is (sender == caller)
    assert verified["message"] == dict(text=text, sequence=int(text is not None),
                                       through=int(commitment != bytes(32)),
                                       commitment=base64.b64encode(commitment).decode())
    original = json.loads(dest.read_bytes())
    assert original["session"] == verified["session"]
    digest = check_statement(binary, profile, original, sender, text, commitment)
    bad = dest.with_suffix(".damaged")
    for name, altered in (("session", flip(original["session"])), ("record", flip(original["record"])),
                          ("record", flip(original["record"], 49 if text else 17)),
                          ("sender_is_caller", not original["sender_is_caller"]),
                          ("recipient", sender)):
        bad.write_text(json.dumps({**original, name: altered}))
        pki(cli, "verify-chat", profile, bad, reject=True)
    return original["session"], digest


def check_wire(data, probes):
    """Audit the complete byte stream across arbitrary TCP read boundaries."""
    assert data
    for text in probes:
        assert text.encode() not in data, "literal chat text escaped the encrypted transport"
    while data:
        digits, _, remainder = data.partition(b" ")
        assert digits.isdigit() and len(digits) <= 4
        length = int(digits)
        assert 4 < length <= 2308 and len(remainder) >= length
        assert remainder.startswith(b"\x00LW3"), "non-strict DATA record"
        data = remainder[length:]


def chat(cli, binary, folder, calls):
    profiles = [folder / f"{call}.json" for call in calls]
    first, reply = "Cobalt private probe 40918", "Rosewood reply probe 59835"
    with ExitStack() as stack:
        a, b, relay = connect(stack, cli, calls, profiles)
        a.enter(first)
        a.expect("Modem acknowledged queued text #1", seconds=10)
        b.expect(f"<{calls[0]:9} |E> {first}", seconds=10)
        session, first_digest = proof(cli, binary, b, profiles[1], calls[0], calls[0], first,
                                      bytes(32))
        b.enter(reply)
        b.expect("Modem acknowledged queued text #1", seconds=10)
        a.expect(f"<{calls[1]:9} |E> {reply}", seconds=10)
        a.expect("Peer received through #1", seconds=10)
        reply_session, reply_digest = proof(cli, binary, a, profiles[0], calls[1], calls[0],
                                            reply, first_digest)
        assert session == reply_session
        a.enter("/ack")
        a.expect("Receipt queued", seconds=10)
        b.expect("Peer received through #1", seconds=10)
        ack_session, _ = proof(cli, binary, b, profiles[1], calls[0], calls[0], None, reply_digest)
        assert session == ack_session
        b.enter("/ack")
        b.expect("No receipt due", seconds=10)
        disconnect(a, b, calls)
    for wire in relay.wire:
        check_wire(wire, (first, reply))
    print(f"PASS {calls[0]} to {calls[1]}, strict handshake, encrypted text, receipts, "
          f"proof checks and clean shutdown, DATA bytes {len(relay.wire[0])}/{len(relay.wire[1])}",
          flush=True)
    return session


def proof_limit(cli, folder):
    profile = folder / (CALLS[1] + ".json")
    original = profile.with_suffix(f".{CALLS[0]}.message").read_bytes()
    padded = folder / "padded.proof"
    # Only trailing JSON whitespace changes at the size boundary.
    assert len(original) < 8192
    padded.write_bytes(original.ljust(8192))
    assert json.loads(pki(cli, "verify-chat", profile, padded))["verified_sender"] == CALLS[0]
    padded.write_bytes(original.ljust(8193))
    pki(cli, "verify-chat", profile, padded, reject=True)
    print("PASS valid 8192-byte proof accepted and 8193-byte proof rejected", flush=True)


def interrupted_line(cli, folder):
    profiles = [folder / f"{call}.json" for call in CALLS]
    dropped = "Discard this incomplete line"
    fresh = "Only this new line"
    with ExitStack() as stack:
        a, b, relay = connect(stack, cli, CALLS, profiles)
        start = len(relay.wire[0])
        relay.cut = start + len(b"2308 ") + 2308
        a.enter(dropped)
        a.expect("Delivery unconfirmed. Nothing will be resent.", seconds=10)
        b.rows("Incomplete incoming record discarded.", f"{CALLS[0]} disconnected")
        assert relay.wire[0][start:].startswith(b"2308 \x00LW3")
        check_wire(relay.wire[0][start:], [dropped])
        proof_path = folder / "incomplete.proof"
        b.enter(f"/proof {proof_path}")
        b.rows("Proof export failed")
        assert not proof_path.exists()
        with b.changed:
            assert dropped.encode() not in b.output
        for station in (a, b):
            with station.changed:
                station.output.clear()
        # Reuse the same processes and peer window. Fresh text must be #1.
        a.enter(f"/connect {CALLS[1]}")
        ready(a, b, CALLS)
        a.enter(fresh)
        a.expect("Modem acknowledged queued text #1", seconds=10)
        b.rows(f"<{CALLS[0]:9} |E> {fresh}")
        with b.changed:
            assert dropped.encode() not in b.output
        fresh_path = folder / "reconnected.proof"
        b.enter(f"/proof {fresh_path}")
        b.expect("Saved signed message", seconds=10)
        verified = json.loads(pki(cli, "verify-chat", profiles[1], fresh_path))
        assert verified["message"]["sequence"] == 1 and verified["message"]["text"] == fresh
        disconnect(a, b, CALLS)
    print("PASS final fragment withheld, incomplete proof refused and no resend on reconnect",
          flush=True)


def reject_options(cli, folder):
    """Reject incompatible CLI modes before attempting to attach to a modem."""
    profile = folder / (CALLS[0] + ".json")
    with ExitStack() as stack:
        master, slave = pty.openpty()
        stack.callback(os.close, master)
        stack.callback(os.close, slave)
        ports = []
        for _ in range(2):
            # Reserve unused local ports without accepting any connections.
            sock = stack.enter_context(socket.socket())
            sock.bind(("127.0.0.1", 0))
            ports.append(str(sock.getsockname()[1]))
        plain = subprocess.run([cli, "chat", CALLS[0], *ports], stdin=slave, stdout=slave,
                               stderr=subprocess.PIPE, start_new_session=True, timeout=10)
        assert plain.returncode and b"LINKWISE_PQ_STATE requires strict" in plain.stderr, plain
        for extra, error in (
            (["--enroll"], b"strict chat cannot use enrollment"),
            (["--secure-config", profile], b"strict chat cannot use enrollment"),
            (["--varac"], b"VarAC text mode cannot use Linkwise PKI"),
        ):
            command = [cli, "chat", "--pki", profile, *extra, CALLS[0], *ports]
            result = subprocess.run(command, stdin=slave, stdout=slave, stderr=subprocess.PIPE,
                                    start_new_session=True, timeout=10)
            assert result.returncode > 0 and error in result.stderr, result
    print("PASS refused enrollment, file credentials and VarAC mode", flush=True)


def reject_session(cli, folder, binary):
    other = folder / "unrelated"
    issue(other, binary)
    for downgrade in (True, False):
        source = folder if downgrade else other
        profiles = [source / (CALLS[0] + ".json"), folder / (CALLS[1] + ".json")]
        with ExitStack() as stack:
            if not downgrade:
                mismatched = folder / "unrelated-state"
                mismatched.mkdir(mode=0o700)
                stack.enter_context(patch.dict(os.environ, LINKWISE_PQ_STATE=str(mismatched)))
                for profile in profiles:
                    pki(cli, "pq-enroll", profile, pin(cli, profile))
            a, b, relay = dial(stack, cli, CALLS, profiles, downgrade=downgrade)
            if downgrade:
                draft = "Keep this local draft"
                b.rows("Connected at BW500")
                b.enter(draft)
                b.rows("wait for peer verification", draft)
                relay.inject.set()
            for station in (a, b):
                station.rows("Connected at BW500", "Disconnected")
                with station.changed:
                    assert b"Verified peer" not in station.output
                    assert b"Encryption enabled" not in station.output
                    assert PLAINTEXT not in station.output
            failed = b"Verification failed" if downgrade else b"Encryption failed"
            assert failed in a.output or failed in b.output
            assert relay.wire[0]
            if downgrade:
                b.rows("Verification failed", "Disconnected", draft)
                assert not relay.wire[1]
                os.write(b.pty, b"\x15")  # Clear retained draft with Ctrl-U.
            a.quit()
            b.quit()
    print("PASS refused unsigned DATA and unrelated trust, retained the unsent draft",
          flush=True)


def state_checks(cli, folder):
    local = CALLS[0]
    profile = folder / (local + ".json")
    root = Path(os.environ["LINKWISE_PQ_STATE"])
    state = root / profile.name
    previous = state.read_bytes()
    manifest_pin = pin(cli, profile)
    pki(cli, "pq-enroll", profile, manifest_pin, reject=True)
    pki(cli, "pq-rotate", profile, manifest_pin, reject=True)
    assert state.read_bytes() == previous
    state.rename(root / "saved")
    pki(cli, "check", profile, reject=True)
    pki(cli, "pq-enroll", profile, "00" * 32, reject=True)
    pki(cli, "pq-rotate", profile, manifest_pin, reject=True)
    assert not state.exists()
    state.symlink_to(root / "saved")
    pki(cli, "check", profile, reject=True)
    state.unlink()
    state.write_bytes(previous[:-1])
    pki(cli, "check", profile, reject=True)
    pki(cli, "pq-enroll", profile, manifest_pin, reject=True)
    assert state.read_bytes() == previous[:-1]
    checksum = json.loads(previous)["checksum"].encode()
    flipped = (b"0" if checksum[:1] != b"0" else b"1") + checksum[1:]
    state.write_bytes(previous.replace(checksum, flipped))
    pki(cli, "check", profile, reject=True)
    (root / "saved").replace(state)
    root.chmod(0o755)
    pki(cli, "check", profile, reject=True)
    root.chmod(0o700)
    with patch.dict(os.environ, LINKWISE_PQ_STATE="relative"):
        pki(cli, "check", profile, reject=True)
    pki(cli, "check", profile)
    print("PASS enrollment requires an independent pin and intact private state", flush=True)


def recovery(cli, folder, binary, had_chat):
    """Exercise planned renewal, key loss and independent issuer replacement."""
    local, peer = CALLS
    profiles = [folder / (call + ".json") for call in CALLS]
    active = Path(os.environ["LINKWISE_PQ_STATE"])
    with patch.dict(os.environ, LINKWISE_PQ_STATE=str(folder / "renewal-state")):
        # A second disposable installation allows the main one to test
        # revocation of the original keys, including on a live session.
        state = Path(os.environ["LINKWISE_PQ_STATE"])
        state.mkdir(mode=0o700)
        for profile in profiles:
            pki(cli, "pq-enroll", profile, pin(cli, profile))
        history = folder / "archive.json"
        history.write_bytes(pki(cli, "archive-chat", profiles[1], local))
        fingerprint = hashlib.sha256(history.read_bytes()).hexdigest()
        proof = profiles[1].with_suffix(f".{local}.message")

        def ssl(*args):
            return openssl(binary, folder, *args)

        # A new, correctly signed cert under a compromised key cannot
        # recover either the station or its peer, even with a new pin.
        ssl("req", "-new", "-config", "ca.conf", "-key", local + ".key",
            "-subj", "/CN=Reissued", "-out", "reuse.csr")
        ssl("ca", "-batch", "-notext", "-config", "ca.conf", "-extfile", local + ".conf",
            "-extensions", "leaf", "-in", "reuse.csr", "-out", "reuse.pem")
        reused = hashlib.sha256(ssl("x509", "-in", "reuse.pem", "-outform", "DER")).hexdigest()
        for profile in profiles:
            doc = json.loads(profile.read_bytes())
            doc["trust_generation"] = 2
            if profile.stem == local:
                doc["signing"].update(certificate="reuse.pem", sha256=reused)
            else:
                doc["peers"][local].update(signing_certificate="reuse.pem", signing_sha256=reused)
            path = folder / ("reuse-" + profile.name)
            path.write_text(json.dumps(doc))
            pki(cli, "pq-rotate", path, pin(cli, path), reject=True)
            pki(cli, "check", profile)

        ssl("genpkey", "-algorithm", "ML-DSA-65", "-provparam",
            "ml-dsa.output_formats=seed-only", "-out", "new.key")
        ssl("req", "-new", "-config", "ca.conf", "-key", "new.key",
            "-subj", "/CN=Renewed", "-out", "new.csr")
        ssl("ca", "-batch", "-notext", "-config", "ca.conf", "-extfile", local + ".conf",
            "-extensions", "leaf", "-in", "new.csr", "-out", "new.pem")
        leaf = hashlib.sha256(ssl("x509", "-in", "new.pem", "-outform", "DER")).hexdigest()
        renewed = []
        for profile in profiles:
            doc = json.loads(profile.read_bytes())
            doc["trust_generation"] = 2
            if profile.stem == local:
                doc["signing"] = dict(certificate="new.pem", private_key="new.key", sha256=leaf)
            else:
                doc["peers"][local].update(signing_certificate="new.pem", signing_sha256=leaf)
            path = folder / ("new-" + profile.name)
            path.write_text(json.dumps(doc))
            digest = pin(cli, path)
            saved = (state / profile.name).read_bytes()
            pki(cli, "check", path, reject=True)
            pki(cli, "pq-rotate", path, pin(cli, profile), reject=True)
            assert (state / profile.name).read_bytes() == saved
            pki(cli, "check", profile)
            pki(cli, "pq-rotate", path, digest)
            pki(cli, "check", path)
            pki(cli, "check", profile, reject=True)
            old = json.loads(profile.read_bytes())
            old["trust_generation"] = 3
            retired = folder / ("retired-" + profile.name)
            retired.write_text(json.dumps(old))
            pki(cli, "pq-rotate", retired, pin(cli, retired), reject=True)
            pki(cli, "check", path)
            renewed.append(path)

        # A separately authenticated replacement CA and fresh keys must
        # work without access to the lost signing key or the old issuer.
        replacement = folder / "replacement"
        issue(replacement, binary)
        (folder / "new.key").unlink()
        pki(cli, "check", renewed[0], reject=True)
        for path, old in zip(renewed, profiles):
            fresh = replacement / old.name
            doc = json.loads(fresh.read_bytes())
            for generation in (4, 3):
                doc["trust_generation"] = generation
                fresh.write_text(json.dumps(doc))
                pki(cli, "pq-rotate", fresh, pin(cli, fresh), reject=generation == 4)
            pki(cli, "check", fresh)
            pki(cli, "check", path, reject=True)
            pki(cli, "check", old, reject=True)
        if had_chat:
            current = replacement / profiles[1].name
            pki(cli, "verify-chat", current, proof, reject=True)
            pki(cli, "verify-chat-history", history, "00" * 32, proof, reject=True)
            for kind in ("message", "receipt"):
                item = profiles[1].with_suffix(f".{local}.{kind}")
                result = json.loads(pki(cli, "verify-chat-history", history, fingerprint, item))
                assert result["trust"] == "pinned_archive_only"
                assert result["kind"] == kind and result["verified_sender"] == local
                for field in ("historical_trust", "signing_time", "revocation"):
                    assert result[field] == "unknown"
            print("PASS retired proofs and receipts verify only as pinned historical evidence",
                  flush=True)
    assert Path(os.environ["LINKWISE_PQ_STATE"]) == active
    print("PASS generation control, key retirement, lost key and replacement CA", flush=True)


def revoke(cli, folder, binary, had_chat, live):
    old = (folder / "ca.crl").read_bytes()
    profiles = [folder / (call + ".json") for call in CALLS]
    with ExitStack() as stack:
        if live:
            # Keep the caller's CRL unchanged to isolate the peer's refresh.
            caller = json.loads(profiles[0].read_bytes())
            caller["revocation_lists"] = ["original.crl"]
            (folder / "original.crl").write_bytes((folder / "ca.crl").read_bytes())
            profiles[0].write_text(json.dumps(caller))
            a, b, _ = connect(stack, cli, CALLS, profiles)
        openssl(binary, folder, "ca", "-config", "ca.conf", "-revoke", CALLS[0] + ".pem")
        openssl(binary, folder, "ca", "-config", "ca.conf", "-gencrl", "-out", "fresh.crl")
        (folder / "fresh.crl").replace(folder / "ca.crl")
        if live:
            b.expect("Verification failed", seconds=45)
            b.expect("Revoked", seconds=5)
            for station in (a, b):
                station.expect(" | idle | ", seconds=10)
                station.quit()
            print("PASS live CRL refresh closed the session after peer revocation", flush=True)
            caller["revocation_lists"] = ["ca.crl"]
            profiles[0].write_text(json.dumps(caller))
    for call in CALLS:
        profile = folder / (call + ".json")
        pki(cli, "check", profile, reject=True)
    if had_chat:
        profile = folder / (CALLS[1] + ".json")
        proof_path = profile.with_suffix(f".{CALLS[0]}.message")
        assert proof_path.is_file()
        pki(cli, "verify-chat", profile, proof_path, reject=True)
    (folder / "ca.crl").write_bytes(old)
    for profile in profiles:
        pki(cli, "check", profile, reject=True)
        # The older list is valid by itself. Only the saved CRL floor blocks it.
        doc = json.loads(profile.read_bytes())
        doc["trust_generation"] = 2
        staged = folder / ("stale-" + profile.name)
        staged.write_text(json.dumps(doc))
        pki(cli, "pq-rotate", staged, pin(cli, staged), reject=True)
    print("PASS local and peer revocation persists after restart and CRL rollback", flush=True)


def plain_default(cli):
    """Installing the provider alone must not select an encrypted channel."""
    with ExitStack() as stack:
        stack.enter_context(patch.dict(os.environ))
        os.environ.pop("LINKWISE_PQ_STATE", None)
        relay = Loopback(stack, CALLS, False)
        chat_type = terminal_driver()
        a, b = [chat_type(stack, cli, call, relay.ports[i]) for i, call in enumerate(CALLS)]
        b.enter("/listen on")
        b.expect("Listening enabled")
        a.enter(f"/connect {CALLS[1]}")
        for station in (a, b):
            station.expect("Chat v2 ready", seconds=15)
        text = "Plain default probe 0847"
        a.enter(text)
        b.expect(f"<{CALLS[0]:9}   > {text}", seconds=15)
        disconnect(a, b, CALLS)
    assert text.encode() in relay.wire[0], "plain probe absent from caller DATA"
    for wire in relay.wire:
        assert b"\0LW2" in wire and b"\0LW3" not in wire, "unexpected default chat protocol"
    print("PASS default chat between two fresh terminals uses unencrypted v2", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--generate-only", type=Path,
                      help="retain disposable credentials in this new private directory")
    mode.add_argument("--cli", type=Path, help="linkwise built with experimental-pq-chat")
    parser.add_argument("--openssl", default="openssl", help="OpenSSL 3.5+ executable")
    parser.add_argument("--plain-only", action="store_true",
                        help="test ordinary chat without profiles or OpenSSL")
    parser.add_argument("--pki-only", action="store_true", help="skip interactive chat checks")
    parser.add_argument("--live-revocation", action="store_true",
                        help="also test a live CRL update during a call (adds about 30 seconds)")
    parser.add_argument("--live-expiry", action="store_true",
                        help="also test a signing certificate expiring during a call (30 seconds)")
    args = parser.parse_args()
    if not __debug__:
        parser.error("these checks require enabled Python assertions")
    if (args.live_revocation or args.live_expiry) and (not args.cli or args.pki_only):
        parser.error("live credential tests require a full --cli run")
    if args.pki_only and not args.cli:
        parser.error("--pki-only requires --cli")
    if args.plain_only and (not args.cli or args.pki_only or args.live_revocation or args.live_expiry):
        parser.error("--plain-only requires --cli and no other test mode")
    if args.cli and not args.pki_only:
        plain_default(args.cli)
        if args.plain_only:
            return
    binary = shutil.which(args.openssl)
    if binary is None:
        parser.error("provide OpenSSL 3.5+ via --openssl")
    binary = Path(binary).absolute()
    os.umask(0o077)
    if args.generate_only:
        if args.generate_only.exists():
            parser.error("--generate-only requires a new directory")
        issue(args.generate_only, binary)
        print("Retained test keys and profiles in", args.generate_only)
        return
    with tempfile.TemporaryDirectory(prefix="lw-pq-") as scratch:
        folder = Path(scratch).resolve() / "bench"
        issue(folder, binary)
        enroll(args.cli, folder)
        state_checks(args.cli, folder)
        check_profiles(args.cli, folder, binary)
        certificate_dates(args.cli, folder, binary)
        if args.live_expiry:
            live_expiry(args.cli, folder, binary)
        if not args.pki_only:
            reject_options(args.cli, folder)
            first = chat(args.cli, binary, folder, CALLS)
            second = chat(args.cli, binary, folder, CALLS[::-1])
            assert first != second, "reused session"
            proof_limit(args.cli, folder)
            interrupted_line(args.cli, folder)
            reject_session(args.cli, folder, binary)
        recovery(args.cli, folder, binary, not args.pki_only)
        revoke(args.cli, folder, binary, not args.pki_only, args.live_revocation)


if __name__ == "__main__":
    main()
