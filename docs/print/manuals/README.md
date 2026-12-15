# Linkwise operator manuals · 15 December 2026

- [Open the 49-page command manual](command-manual.pdf) or [get its LaTeX source](command-manual.tex).
- [Open the four-page quick reference](operator-reference.pdf) or [get its LaTeX source](operator-reference.tex).

The command manual combines six [English man pages at revision a8fddd9](https://github.com/8r4n/linkwise/tree/a8fddd96f045533540f3d61e1ddbbe681f833d36/docs/man).
Select a topic on the first page to jump to the instructions. Use the
footer to return to the contents. The quick reference starts with an
offline binary round trip. The published 0.1.1 preview predates the
separate chat, mail and PKI pages.

Each file stands alone. Follow the font and package requirements at
the top of its source. Run LuaLaTeX twice in a writable directory, substituting the local
filename in the sample compiler command.
These dated editions do not regenerate automatically when the roff
sources change. The website copies each edition to its public
[manual](https://8r4n.github.io/linkwise/manuals/command-manual.pdf)
and [quick reference](https://8r4n.github.io/linkwise/manuals/operator-reference.pdf)
addresses during a build.
