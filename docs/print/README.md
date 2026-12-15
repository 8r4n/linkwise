# Linkwise identity cards

Use the [card printer](../../tools/print-pki-card.py) to make a 6 × 4 inch public postcard or a separate, single-sided recovery card. Both designs use type, fine rules and one functional QR code. There is no illustration.

| Input | QR contents | Printed SHA-256 | Handling |
| --- | --- | --- | --- |
| `--qsl` | Original signing-only Linkwise QSL 1 offer | Signing certificate | Public postcard addressed to one peer |
| `--manifest` | Callsigns, generation, station and issuer key fingerprints | Station signing public key | Public comparison with a named peer |
| `--private-key` | One signing key encrypted with an age passphrase | Signing public key | Retain privately. Never mail. |

A public key fingerprint hashes the DER SubjectPublicKeyInfo (SPKI). A certificate fingerprint hashes the certificate. Compare all 64 hexadecimal digits using the corresponding independently authenticated record. The card printer never enrolls a peer, approves a manifest or updates trust.

## Before printing

Use a trusted POSIX host with Python 3.8 or later. Run from the repository root. Install the Python dependencies in a dedicated environment. For private work, prepare and verify dependencies before disconnecting the host.

```sh
python3 -m pip install segno==1.6.6 pyzbar==0.1.9 Pillow
python3 -B tools/print-pki-card.py --help
```

The host also needs the ZBar shared library, Poppler's `pdfinfo` and `pdftoppm`, and LuaLaTeX with geometry, fontspec, microtype, booktabs, graphicx, xcolor, TikZ, TeX Gyre Schola and Latin Modern Mono. Public offers require a Linkwise executable with `qsl inspect`. Pass `--cli /path/to/linkwise` to select it. Private recovery requires an interactive terminal, [age](https://manpages.debian.org/trixie/age/age.1.en.html) and OpenSSL with support for the key algorithm. The ML-DSA-65 test used OpenSSL 3.5.10.

Choose a new output directory under an existing, protected parent. Station identifiers use one to ten uppercase letters or digits. Use `--date YYYY-MM-DD` to set the print date, which otherwise defaults to the host's local date. **The specimen label leaves the QR contents intact.** Use disposable identities for samples.

## Public postcard

To reprint a signing-only offer, supply a single-card PDF or a clear image with exactly one QR symbol. The tool reads the first PDF page. It preserves the offer bytes and replaces the original page design, including any contact notes.

```sh
python3 -B tools/print-pki-card.py --qsl qsl-BB2BB.pdf \
  --specimen --output public-sample
```

See [Linkwise PKI](../../rust/docs/pki.md) for the original `linkwise qsl card` command. Include `--signing-only` when creating the source offer. Inspection reports an unverified offer. Confirm the intended recipient and fingerprint independently before following the separate QSL import procedure.

For strict native chat, use a public manifest previously exported with a compatible `linkwise pki pq-manifest AA1AA.json` build. The selected peer must appear in its policy.

```sh
python3 -B tools/print-pki-card.py --manifest AA1AA.manifest \
  --to BB2BB --specimen --output comparison-sample
```

Compare the full station and issuer SPKI fingerprints and generation through a trusted channel. The comparison QR contains plain text. The manifest approval digest and enrollment process remain separate.

## Private recovery card

Work offline in an encrypted, access-controlled workspace with protected temporary storage and a trusted local printer. Disable cloud sync and job retention. Keep the passphrase in a separate secure location. Protect every copy of the source, PDFs, scans, print jobs and paper. The station name and public fingerprint remain visible.

Use one compact unencrypted PEM signing key, up to 8,192 bytes, with a `PRIVATE KEY` or `EC PRIVATE KEY` header. Select one matching public reference.

```sh
umask 077
python3 -B tools/print-pki-card.py --private-key signing.pem \
  --match-manifest AA1AA.manifest --output retained-card
```

For a signing certificate, replace `--match-manifest AA1AA.manifest` with `--match-cert signing-cert.pem --station AA1AA`. Confirm the callsign separately when supplying it by hand. The tool checks the derived SPKI against the reference before encryption. At the age prompts, set a strong unique passphrase and enter it again for the recovery check. The tool compares every byte of the recovered PEM with the original in memory.

A recovery card covers one key. Maintain separate protected backups of the current profile, certificates, trust state, revocation records and generation history. Loss of the passphrase can make the card unusable.

## Paper and printer settings

The generated `card.tex` is self-contained LuaLaTeX source. `card.pdf` uses 6 × 4 inch landscape stock. `letter.pdf` uses portrait US Letter with trim marks. Private filenames start with `PRIVATE-`. Select exactly one PDF and set **Actual Size (100%)**. Disable fit, additional pages per sheet and booklet settings.

| PDF | Sides | Printer setting |
| --- | --- | --- |
| Public `letter.pdf` | Two identical postcards on one sheet | Portrait duplex, flip on long edge |
| Public `card.pdf` | One postcard with postal reverse | Landscape duplex, flip on short edge |
| Either private PDF | One recovery card with blank reverse | Simplex, one copy |

Use uniform laser-compatible cardstock within the printer's feed limits. For a 6 × 4 inch mailed card, use 0.007–0.016 inch thickness. Trim squarely to the marks. Keep the lower right of the address side clear. Check [USPS DMM 201 §1.2.1](https://pe.usps.com/text/dmm300/201.htm) and [DMM 202 §5.1.1](https://pe.usps.com/text/dmm300/202.htm) for dimensions and the barcode clear zone. Verify postage separately. First print a disposable sample, measure it, check both orientations and scan the trimmed card with the full white QR margin visible.

## Restore a retained card offline

1. On a trusted, disconnected host, compare the printed callsign and all 64 SPKI fingerprint digits against your independently stored current record. Stop on mismatch, unknown key status or missing independent evidence.
2. Scan the card locally to `scan.png` in a protected workspace. Run the following in that directory. It creates a fresh directory and writes the encrypted QR payload directly to a file. The age command writes the recovered plaintext key only to a restricted file. The final command displays the hash of the derived public key.

```sh
(
  set -eu
  umask 077
  mkdir recovery
  python3 -B - <<'PY'
from pathlib import Path
from PIL import Image
from pyzbar.pyzbar import decode, ZBarSymbol

with Image.open("scan.png") as image:
    symbols = decode(image, symbols=[ZBarSymbol.QRCODE])
if len(symbols) != 1:
    raise SystemExit("Expected a single recovery symbol")
data = symbols[0].data
if not data.startswith(b"-----BEGIN AGE ENCRYPTED FILE-----"):
    raise SystemExit("Expected an armored age file")
with Path("recovery/key.age").open("xb") as stream:
    stream.write(data)
PY
  age --decrypt --output recovery/key.pem recovery/key.age
  openssl pkey -in recovery/key.pem -pubout -outform DER -out recovery/key.spki
  openssl dgst -sha256 recovery/key.spki
)
```

3. Compare the recovered SPKI hash with both the printed fingerprint and the independent record. Stop after any error or mismatch. Treat partial output as sensitive and unusable. Keep the original station files untouched. Check current policy, revocation, retirement and generation before any authorized restoration. Restoring a key confers no enrollment or authority to resume service.

## Failure checks

The printer refuses an existing output path, a mismatched key, an unreadable or ambiguous QR, a combined QSL offer, an unlisted peer or a symbol too dense for four dots per module at 300 dpi. It checks page counts and dimensions, flags missing characters and overfull boxes, and compares the first card page's QR bytes at 300 and 600 dpi. If a run fails, inspect the error, protect any partial output and retry in a fresh directory. Keep the original key and independent backup until a physical print has passed a separate recovery trial.

[Bench results and remaining checks](../../lab-notes/2026-12-15-pki-card.md)
