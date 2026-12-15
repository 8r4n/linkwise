"""Check the offline PQ chat sample with OpenSSL or reconstruct it from NIST inputs.

See lab-notes/2026-12-15-pq-vectors.md for usage, provenance and scope.
"""

import argparse
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.request import urlopen

SAMPLE = Path(__file__).resolve().parents[1] / "rust/src/pki/chat_tls/strict/acvp.json"
DIGEST = "142de76226407a723852671b923ed6d7ac63068d059f2761da103d2f8a136319"
BASE = "https://raw.githubusercontent.com/usnistgov/ACVP-Server"
REV = "c719d09ba78c58c8a2083f0967c23fafb2e088bc"
POSITIVE = "112690e8484dba7077709a05b1f3af58ddefdd5d"
PINS = {
    (REV, "ML-DSA-keyGen-FIPS204/prompt.json"):
        "e452891e6849605ece0dedaf0d4cd216cda283abd950d7503921e7b46a3f7953",
    (REV, "ML-DSA-keyGen-FIPS204/expectedResults.json"):
        "2de20e48f07d0e3895b84197917f564504670f17c368a36eae1eed4bc20dbf85",
    (REV, "ML-DSA-sigVer-FIPS204/prompt.json"):
        "c079f98addbde09bb8a577fa37683fa592a32e82ea116f1de21c91eda8c8c9bb",
    (REV, "ML-DSA-sigVer-FIPS204/expectedResults.json"):
        "09404115e6ae01df4d7da39d26923f5e7d0f4f4aa8337968e06151ec322e4013",
    (POSITIVE, "ML-DSA-sigVer-FIPS204/prompt.json"):
        "2a9b7fcbefdd8e69dd6fbe6b4abb7130d855e8429aaa6f4904385e68b7e63d3a",
    (POSITIVE, "ML-DSA-sigVer-FIPS204/expectedResults.json"):
        "33e0ea7dd9c3b0206712da50286ad746864371433977225ab77e8aae76358842",
    (REV, "ML-KEM-encapDecap-FIPS203/internalProjection.json"):
        "42d4cf0816c9998fd43259ffd28773944be096a94dff2140346fa3f6de75f055",
}


def read(mirror, revision, filename):
    path = f"{revision}/gen-val/json-files/{filename}"
    if mirror:
        data = (mirror / path).read_bytes()
    else:
        with urlopen(f"{BASE}/{path}", timeout=60) as source:
            data = source.read(4 * 1024 * 1024)
    if hashlib.sha256(data).hexdigest() != PINS[revision, filename]:
        raise ValueError(f"unexpected SHA-256 for {path}")
    return {g["tgId"]: g for g in json.loads(data)["testGroups"]}


def cases(group):
    return {t["tcId"]: t for t in group["tests"]}


def encode(raw):
    return base64.b64encode(raw).decode("ascii")


def fields(test, *names):
    return {k: encode(bytes.fromhex(test[k])) for k in names}


def sample(mirror):
    seeds = cases(read(mirror, REV, "ML-DSA-keyGen-FIPS204/prompt.json")[2])
    keys = cases(read(mirror, REV, "ML-DSA-keyGen-FIPS204/expectedResults.json")[2])
    result = {"keygen": []}
    for tc in range(26, 51):
        key = fields(seeds[tc], "seed")
        for part in ("pk", "sk"):
            key[f"{part}_sha256"] = encode(hashlib.sha256(bytes.fromhex(keys[tc][part])).digest())
        result["keygen"].append(key)
    for revision, tc, expected in [(POSITIVE, 35, True), (REV, 40, False)]:
        group = read(mirror, revision, "ML-DSA-sigVer-FIPS204/prompt.json")[3]
        outcomes = read(mirror, revision, "ML-DSA-sigVer-FIPS204/expectedResults.json")[3]
        test = cases(group)[tc]
        if (group["parameterSet"], group["signatureInterface"], group["preHash"],
                test["context"]) != ("ML-DSA-65", "external", "pure", ""):
            raise ValueError("wrong ML-DSA verification interface")
        if cases(outcomes)[tc]["testPassed"] is not expected:
            raise ValueError("wrong ML-DSA expected result")
        result[f"sigver_{tc}"] = fields(test, "pk", "message", "signature")

    kem = read(mirror, REV, "ML-KEM-encapDecap-FIPS203/internalProjection.json")
    for group, tc, parts in [(5, 86, ("dk", "c", "k")), (5, 87, ("dk", "c", "k")),
                             (9, 126, ("dk", "ek")), (10, 136, ("ek",))]:
        test = cases(kem[group])[tc]
        if kem[group]["parameterSet"] != "ML-KEM-768" or test["testPassed"] is not (tc == 86):
            raise ValueError("wrong ML-KEM case")
        if tc == 87:
            z = bytes.fromhex(test["dk"])[-32:]
            if hashlib.shake_256(z + bytes.fromhex(test["c"])).digest(32) != bytes.fromhex(test["k"]):
                raise ValueError("unexpected implicit rejection secret")
        result[f"kem_{tc}"] = fields(test, *parts)
    return (json.dumps(result, sort_keys=True, indent=2) + "\n").encode("ascii")


def openssl_check(openssl, data):
    # Fixed DER prefixes for test cases of exactly these lengths. The input is
    # pinned and public. These are never used to parse or encode station keys.
    seed_pkcs8 = bytes.fromhex("3034020100300b060960864801650304031204228020")
    public_spki = bytes.fromhex("308207b2300b0609608648016503040312038207a100")
    expanded_pkcs8 = bytes.fromhex("30820978020100300b06096086480165030404020482096404820960")

    def raw(test, name):
        return base64.b64decode(test[name], validate=True)

    def invoke(*args, check=True):
        return subprocess.run([openssl, *args], cwd=directory, check=check, timeout=20,
                              stdin=subprocess.DEVNULL, capture_output=True)

    with tempfile.TemporaryDirectory() as directory:
        key = Path(directory, "key.der")
        print(invoke("version").stdout.decode().strip())
        for tc, test in enumerate(data["keygen"], start=26):
            key.write_bytes(seed_pkcs8 + raw(test, "seed"))
            output = invoke("pkey", "-in", key.name, "-pubout", "-outform", "DER").stdout
            if not output.startswith(public_spki) or len(output) != len(public_spki) + 1952:
                raise ValueError(f"unexpected ML-DSA-65 public key format at tcId {tc}")
            if hashlib.sha256(output[len(public_spki):]).digest() != raw(test, "pk_sha256"):
                raise ValueError(f"incorrect ML-DSA-65 public key at tcId {tc}")
        for tc in (35, 40):
            test = data[f"sigver_{tc}"]
            key.write_bytes(public_spki + raw(test, "pk"))
            for name in ("message", "signature"):
                Path(directory, name).write_bytes(raw(test, name))
            result = invoke("pkeyutl", "-verify", "-rawin", "-pubin", "-inkey", key.name,
                            "-in", "message", "-sigfile", "signature", check=False)
            if tc == 35:
                result.check_returncode()
            elif result.returncode != 1 or result.stdout.strip() != b"Signature Verification Failure":
                raise ValueError("expected ML-DSA-65 signature rejection at tcId 40")
        for tc in (86, 87):
            test = data[f"kem_{tc}"]
            key.write_bytes(expanded_pkcs8 + raw(test, "dk"))
            Path(directory, "ciphertext").write_bytes(raw(test, "c"))
            result = invoke("pkeyutl", "-decap", "-inkey", key.name, "-in", "ciphertext")
            if result.stdout != raw(test, "k"):
                raise ValueError(f"incorrect ML-KEM-768 output at tcId {tc}")
    print("PASS OpenSSL ML-DSA-65 public keys 25, signatures 2, ML-KEM-768 outputs 2")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--mirror", type=Path, help="offline mirror rooted above commit IDs")
    source.add_argument("--download", action="store_true", help="read pinned inputs from GitHub")
    source.add_argument("--openssl", type=Path, help="run offline checks using this OpenSSL 3.5 binary")
    parser.add_argument("--emit", action="store_true", help="write reconstructed JSON to stdout")
    args = parser.parse_args()
    if args.openssl and args.emit:
        parser.error("--emit requires --mirror or --download")
    if args.emit:
        sys.stdout.buffer.write(sample(args.mirror))
        return
    data = SAMPLE.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise SystemExit("unexpected checked-in ACVP sample SHA-256")
    if args.openssl:
        openssl_check(args.openssl.resolve(strict=True), json.loads(data))
    elif sample(args.mirror) != data:
        raise SystemExit("checked-in ACVP sample differs from pinned sources")
    else:
        print("PASS NIST ACVP sample SHA-256", DIGEST)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        detail = error.stderr.decode(errors="replace").strip()
        raise SystemExit(f"OpenSSL command failed ({error.returncode}): {detail}") from None
    except (OSError, subprocess.TimeoutExpired, ValueError) as error:
        raise SystemExit(str(error)) from None
