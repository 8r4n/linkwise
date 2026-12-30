# Linkwise operator manuals · 15 December 2026

- [Open the 56-page command manual](command-manual.pdf) or [get its LaTeX source](command-manual.tex).
- [Open the six-page quick reference](operator-reference.pdf) or [get its LaTeX source](operator-reference.tex).

The command manual combines the six [English man pages](../../man).
Select a task on the first page or use the bookmarks. The footer
returns to the contents. The quick reference starts with an offline
binary round trip and two virtual terminals. Pages 3 and 4 cover
[guided setup](../../install/encrypted-chat.md#guided-setup) and receipt
verification. Pages 5 and 6 walk through signing and verifying chat
and email, including when to require encryption.

The tagged `v0.1.1-preview` predates guided setup and the separate
chat, mail and PKI pages. Check `linkwise pki setup --help` before
starting. The strict profile is experimental and limited to isolated
virtual links. Use separately provisioned version 1 profiles for
signed plaintext chat and protected email.

Each source file stands alone. Follow the font and package requirements
at the top of the source. In a writable directory, run LuaLaTeX twice
for each edition.

~~~sh
for file in command-manual.tex operator-reference.tex
do
  lualatex -no-shell-escape -halt-on-error "$file" &&
    lualatex -no-shell-escape -halt-on-error "$file" || exit 1
done
~~~

These dated editions do not regenerate automatically when the roff
sources change. The website copies each edition to its public
[manual](https://8r4n.github.io/linkwise/manuals/command-manual.pdf)
and [quick reference](https://8r4n.github.io/linkwise/manuals/operator-reference.pdf)
addresses during a build.
