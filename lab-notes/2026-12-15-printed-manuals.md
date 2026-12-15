# Operator reference editions · 15 December 2026

The [printable editions](../docs/print/manuals/README.md) give operators
the complete text and a short first-run guide without requiring access
to a station server. Their source is the six man pages in
[PR #167](https://github.com/8r4n/linkwise/pull/167) at revision
[a8fddd9](https://github.com/8r4n/linkwise/tree/a8fddd96f045533540f3d61e1ddbbe681f833d36/docs/man).
The later Debian packaging change did not modify the manuals.

## Local evidence

Both standalone TeX files compiled in two LuaLaTeX passes. The command
manual contains 49 US Letter pages. Its text matched the normalized
groff and mandoc output, including 61 synopsis entries and 28 code
examples. Checks covered 122 bookmarks and the internal destinations.
The quick reference contains four US Letter pages.

## Publication check

The website media list includes both PDFs and their sources. Public
availability requires the website build and deployment. Verify the
published bytes against the checked-in copies after deployment.
