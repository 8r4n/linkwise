# Native preview dependency audit

15 December 2026 UTC · [Release evidence #141](https://github.com/8r4n/linkwise/issues/141)

The [first audit](https://github.com/8r4n/linkwise/actions/runs/49529621177/job/152490205395)
used 1,650 advisories against 298 locked dependencies. It passed with
five warnings. The following table records the decision for each group.

| Warning | Evidence and action |
| --- | --- |
| [RUSTSEC-2026-0253](https://rustsec.org/advisories/RUSTSEC-2026-0253.html) | The only normal native path to lru 0.16.4 ran through rqrr 0.10.1. Its region cache used byte keys and `pop_lru`. I found no call to the affected `LruCache::pop` operation there. The updated QR reader uses lru 0.18.5, above the patched minimum of 0.18.2. |
| Three withdrawn packages | Replaced serde, serde_core and serde_derive 1.0.229 with 1.0.230. The audit reported withdrawal for all three. It gave no specific exploit for those versions. |
| [RUSTSEC-2026-0543](https://rustsec.org/advisories/RUSTSEC-2026-0543.html) | The advisory covers all chrono versions. The package graph uses chrono directly and transitively. Track migration in [#161](https://github.com/8r4n/linkwise/issues/161) and leave the warning visible. |

The local dependency notice generator passed for the six native targets.
The locked Linux graph now reaches lru 0.18.5 through rqrr 0.11.0.
Neither cryptographic provider selection nor chat policy changed.

## Photo test boundary

The existing full [postcard test](../tools/test-qsl.py) reached the
protected mail check on the extracted Ubuntu ARM64 baseline. System
OpenSSL without a FIPS CMS configuration failed there as expected. That
trial cannot establish encrypted mail interoperability.

The new explicit signing-only mode exercised both paper sizes at 300 dpi,
wrong fingerprint, wrong recipient and absent CA pin, automatic JPEG
intake, idempotent import and reverse exchange. That baseline passed
with the old QR reader. The Linux security workflow repeats this test on
the updated build. The complete mail test still requires its original
provider configuration. No station identity or radio was used.

## Lockfile correction

The [first updated Linux build](https://github.com/8r4n/linkwise/actions/runs/49531301690/job/152496010516)
failed before running the crypto tests. Cargo also changed bindgen 0.73.2
to use syn 2, although prettyplease 0.3.0 consumes syn 3 syntax trees.
The two crates could no longer exchange a parsed file. The correction
restores the exact original bindgen lock entry. The locked dependency tree
again places both consumers on syn 3.0.9, while the older bindgen 0.72.1
uses its original syn 2. The six target notice checks passed again. Neither
the dependency notice checks nor Cargo metadata alone prove compilation.
