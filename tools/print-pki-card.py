#!/usr/bin/env python3
"""Typeset public QSL, key comparison or isolated private recovery cards. See docs/print/README.md."""
import argparse
import hashlib
import os
import datetime
import json
from pathlib import Path
import re
import subprocess
import tempfile

from PIL import Image
from pyzbar.pyzbar import decode, ZBarSymbol
import segno

TEMPLATE = Path(__file__).resolve().parents[1] / "docs/print/pki-card.tex.in"
CALL = r"[A-Z0-9]{1,10}"


def check_call(value):
    if not re.fullmatch(CALL, value):
        raise ValueError("Use a station identifier of 1 to 10 uppercase letters or digits")
    return value


def digest(value):
    hexdigits = value.replace(":", "").upper()
    if not re.fullmatch("[0-9A-F]{64}", hexdigits):
        raise ValueError("Expected a full SHA-256 fingerprint")
    return hexdigits


def scan(path):
    with Image.open(path) as image:
        symbols = decode(image, symbols=[ZBarSymbol.QRCODE])
    if len(symbols) != 1:
        raise ValueError("Expected one readable QR symbol")
    return symbols[0].data


def render(pdf, dpi, stem):
    subprocess.run(["pdftoppm", "-singlefile", "-png", "-r", str(dpi), pdf, stem], check=True)
    return stem.with_suffix(".png")


def offer(args):
    # Inspect a public offer. The typesetter never needs a profile's private key.
    with tempfile.TemporaryDirectory() as temp:
        path = args.qsl
        if path.suffix.lower() == ".pdf":
            path = render(path, 300, Path(temp) / "card")
        qr = scan(path)
        if not qr.startswith(b"LINKWISE-QSL1:"):
            raise ValueError("Expected a Linkwise offer")
        payload = Path(temp) / "payload.txt"
        payload.write_bytes(qr)
        summary = subprocess.check_output([args.cli, "qsl", "inspect", payload], text=True)
        match = re.search(rf"^QSL card from ({CALL}) to ({CALL}) \(unverified\)", summary)
        pin = re.search(r"Signing certificate SHA-256 ([0-9a-fA-F:]+)", summary)
        if not match or not pin or summary.strip().count("SHA-256") != 1:
            raise ValueError("Use a signing-only Linkwise card")
        return qr, dict(FROM=match[1], TO=match[2], KIND="PUBLIC CERTIFICATE", ROLE="SIGNING CERTIFICATE",
                        HASHLABEL="Certificate fingerprint", PIN=digest(pin[1]))


def compare(args):
    doc = json.loads(args.manifest.read_bytes())
    policy = doc["policy"]
    if policy["format"] != "linkwise/chat/3/enrollment/1/p256_mlkem768_mldsa65":
        raise ValueError("Expected the strict enrollment manifest")
    local = check_call(policy["station"])
    peer = check_call(args.to)
    if peer not in policy["peers_cert_sha256"] or peer == local:
        raise ValueError("Select a peer in the public manifest")
    pin = digest(doc["station_spki_sha256"][local])
    generation = int(policy["generation"])
    if generation < 1 or generation >= 2 ** 64:
        raise ValueError("Invalid generation")
    # A human-readable comparison record. Never put a manifest approval pin on a card.
    qr = (f"Linkwise / ML-DSA-65 / generation {generation}\nFrom {local} to {peer}\n"
          f"Signing SPKI SHA-256 {pin}\n"
          f"Issuer SPKI SHA-256 {digest(policy['issuer_spki_sha256'])}\n"
          "Compare independently. Does not authorize enrollment.").encode("ascii")
    return qr, dict(FROM=local, TO=peer, KIND="KEY COMPARISON", ROLE="ML-DSA-65 SIGNING KEY",
                    HASHLABEL="Public key fingerprint", PIN=pin)


def symbol(data):
    qr = segno.make_qr(data, error="M", boost_error=False, mode="byte")
    width = qr.symbol_size(border=4)[0]
    scale = 194 / width
    if scale * 300 / 72 < 4:
        raise ValueError("Too dense for four printer dots per module at 300 dpi")
    # Numeric PDF operands only. Never interpolate QR payloads into TeX.
    rows = []
    for y, row in enumerate(qr.matrix_iter(border=4)):
        runs = re.finditer("1+", "".join(map(str, row)))
        rows.append(" ".join(f"{m.start()} {width-y-1} {m.end()-m.start()} 1 re" for m in runs))
    return f"{scale:.9f}", "\n".join(filter(None, rows))


def private_card(args):
    # The normal printer has no path to private data. Only this explicit mode
    # reads one local key. age owns the passphrase prompt on the controlling TTY.
    with args.private_key.open("rb") as source:
        pem = source.read(8193)
    if not re.fullmatch(rb"-----BEGIN (PRIVATE KEY|EC PRIVATE KEY)-----\r?\n"
                        rb"[A-Za-z0-9/+=\r\n]+-----END \1-----\n", pem.strip() + b"\n") or len(pem) > 8192:
        raise ValueError("Expected one compact unencrypted PEM key")
    pub = subprocess.check_output(["openssl", "pkey", "-pubout", "-outform", "DER"], input=pem)
    key_hash = hashlib.sha256(pub).hexdigest().upper()
    if args.match_manifest:
        doc = json.loads(args.match_manifest.read_bytes())
        call = check_call(doc["policy"]["station"])
        expected = digest(doc["station_spki_sha256"][call])
    else:
        call = check_call(args.station)
        cert = subprocess.check_output(["openssl", "x509", "-pubkey", "-noout", "-in", args.match_cert])
        expected = hashlib.sha256(subprocess.check_output(
            ["openssl", "pkey", "-pubin", "-outform", "DER"], input=cert)).hexdigest().upper()
    if key_hash != expected:
        raise ValueError("Key does not match the selected public identity")
    armored = subprocess.check_output(["age", "-p", "-a"], input=pem)
    if not armored.startswith(b"-----BEGIN AGE ENCRYPTED FILE-----"):
        raise ValueError("Missing age armor")
    if subprocess.check_output(["age", "-d"], input=armored) != pem:
        raise ValueError("Recovery test failed")
    return armored, dict(FROM=call, ROLE="SIGNING", PIN=key_hash)


def layout(private):
    # Remove the unused side definitions so no private PDF can accidentally
    # acquire a postal reverse or a duplicate during imposition.
    if private:
        placement = r"\begin{scope}[shift={(90,252)}]#1\trimmarks\end{scope}"
    else:
        placement = (r"\foreach \offset in {75,429}{"
                     r"\begin{scope}[shift={(90,\offset)}]#1\trimmarks\end{scope}}")
    return r"""\newcommand{\side}[1]{\null
  \begin{tikzpicture}[remember picture,overlay,x=1bp,y=1bp,inner sep=0pt,outer sep=0pt]
    \begin{scope}[shift={(current page.south west)}]
    \ifdefined\LetterSheet """ + placement + r"""
    \else #1\fi
    \end{scope}
  \end{tikzpicture}\clearpage}"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--qsl", type=Path, help="Signing-only card PDF or photograph")
    source.add_argument("--manifest", type=Path, help="Public JSON from pki pq-manifest")
    source.add_argument("--private-key", type=Path, help="Explicit offline signing key backup")
    match = parser.add_mutually_exclusive_group()
    match.add_argument("--match-manifest", type=Path, help="Public manifest for the private key")
    match.add_argument("--match-cert", type=Path, help="Public signing certificate for the key")
    parser.add_argument("--station", help="Local callsign for --match-cert")
    parser.add_argument("--to", help="Recipient for a strict comparison")
    parser.add_argument("--cli", default="linkwise", help="Linkwise executable for QSL inspection")
    parser.add_argument("--output", required=True, type=Path, help="New output directory")
    parser.add_argument("--specimen", action="store_true", help="Mark both sides as a sample")
    parser.add_argument("--date", type=datetime.date.fromisoformat, default=datetime.date.today())
    args = parser.parse_args()
    if bool(args.to) != bool(args.manifest):
        parser.error("Use --to only with --manifest")
    private = bool(args.private_key)
    if bool(args.match_manifest or args.match_cert) != private or bool(args.station) != bool(args.match_cert):
        parser.error("A private card requires --match-manifest or --match-cert with --station")
    if os.name != "posix":
        parser.error("Run on a trusted POSIX host")
    os.umask(0o077)
    if args.output.exists():
        parser.error("Choose a new output directory")
    if private:
        qr, fields = private_card(args)
    else:
        qr, fields = offer(args) if args.qsl else compare(args)
    fields["SIDES"] = layout(private)
    fields["RUN"] = r"\side{\vault}" if private else r"\side{\face}\side{\address}"
    key = fields.pop("PIN")
    fields["SCALE"], fields["PATH"] = symbol(qr)
    fields["HEIGHT"] = str(min(26, 142 // len(fields["FROM"])))
    fields["FLAG"] = "SPECIMEN" if args.specimen else "PRIVATE" if private else "QSL 1" if args.qsl else "COMPARE"
    fields["PRINT"] = r"\\".join(" ".join(re.findall(".{4}", key[i:i+16]))
                                  for i in range(0, 64, 16))
    fields["DATE"] = args.date.isoformat()
    text = TEMPLATE.read_text(encoding="utf-8")
    if private:
        text = text[:text.index(r"\newcommand{\face}")] + text[text.index(r"\newcommand{\vault}"):]
        text = text[:text.index(r"\newcommand{\address}")] + text[text.index(r"\newcommand{\trimmarks}"):]
    else:
        fields["METHOD"] = "Linkwise QSL 1" if args.qsl else "Comparison only. No enrollment."
        text = text[:text.index(r"\newcommand{\vault}")] + text[text.index(r"\newcommand{\address}"):]
    for name, value in fields.items():
        token = "@" + name + "@"
        if token not in text:
            raise ValueError(f"Missing template field {name}")
        text = text.replace(token, value)
    args.output.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        src = work / "card.tex"
        src.write_text(text, encoding="utf-8")
        for target in ("card", "letter"):
            command = r"\input{card.tex}"
            if target == "letter":
                command = r"\def\LetterSheet{1}" + command
            for _ in range(2):
                subprocess.run(["lualatex", "-no-shell-escape", "-halt-on-error",
                                "-interaction=nonstopmode", "-jobname=" + target, command],
                               cwd=work, check=True)
            pdf = work / (target + ".pdf")
            log = (work / (target + ".log")).read_text(errors="replace")
            if "Missing character:" in log or "Overfull " in log:
                raise ValueError("Check the fonts and layout")
            info = subprocess.check_output(["pdfinfo", pdf], text=True)
            size = "432 x 288" if target == "card" else "612 x 792"
            pages = 1 if private else 2
            if not re.search(rf"Pages: +{pages}\b", info) or size + " pts" not in info:
                raise ValueError("Unexpected stock or page count")
            if target == "card":
                for dpi in (300, 600):
                    if scan(render(pdf, dpi, work / "print")) != qr:
                        raise ValueError("Reprinted QR did not match the supplied information")
        for name in ("card.tex", "card.pdf", "letter.pdf"):
            target = "PRIVATE-" + name if private else name
            with (args.output / target).open("xb") as destination:
                destination.write((work / name).read_bytes())


if __name__ == "__main__":
    main()
