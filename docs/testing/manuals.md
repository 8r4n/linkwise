# Check the command-line manuals

Run [the manual tests](../../tools/test_manuals.py) from a complete, trusted
source checkout before changing a CLI, terminal command, manual or installer.
The checks read Rust and roff source and stage temporary manual files. They
do not run Linkwise, start a modem, install software or contact the network.

## Run the checks

Use Python 3.8 or later with its standard library. Put `groff` and `mandoc`
on `PATH` for the two rendering tests. No Cargo build, Python packages,
privileged account or station configuration is needed.

From the repository root, run the suite or an individual test.

~~~sh
python3 -B tools/test_manuals.py -v
python3 -B tools/test_manuals.py ManualTests.test_options -v
~~~

A successful run exits zero and ends with `OK`. A missing formatter skips
only that formatter's test. For full coverage, require both tools and check
that neither test was skipped. A failed assertion, rendering diagnostic or
timeout fails the run. The staging check uses a temporary directory and
removes it automatically.

## What the tests compare

| Check | Evidence |
| --- | --- |
| Identity and navigation | The six English pages under [docs/man](../man) have matching filenames, titles, manual sections and names. Each has a synopsis, description and local cross-references. The main page links to every companion. |
| CLI coverage | Literal dispatch patterns in the Rust entry points, help text and the relevant synopsis agree on the main commands and the mail, PKI, QSL and secure transfer subcommands. QSL shares the PKI manual. |
| Options and chat | Options in usage strings and parser literals appear in the appropriate synopsis, including the strict bandwidth selector and Windows service entry. Native and VarAC terminal help and literal slash commands are checked against the chat command headings. |
| Environment | Public help variables appear in the main manual. Chat, mail, PKI and daemon variables have local coverage. The full set of `LINKWISE_` names in Rust source is compared with the manuals, except the demo and test inputs `LINKWISE_BW500_FIXTURES` and `LINKWISE_WIDE_TONE_FIXTURE`. |
| Staging | The suite calls the actual [installer staging function](../../tools/package-modem.py) with compression off and on. It checks the exact section paths, source bytes, zero gzip timestamp and Unix mode 0644. |
| Distribution | The tests check staging destinations and compression choices in DEB, RPM and macOS package builders. They compare source, localization, Debian, RPM and installed-package test lists, including the Debian CI path filter. |
| Rendering | Every page must produce nonempty UTF-8 output without diagnostics from each available formatter. |

## Investigate a failure

To reproduce a rendering problem, substitute the failing page and run
the formatter directly. Keep stderr visible.

~~~sh
groff -mandoc -Tutf8 -ww docs/man/linkwise-chat.1 > /dev/null
mandoc -Tutf8 -Werror docs/man/linkwise-chat.1 > /dev/null
man -l docs/man/linkwise-chat.1
~~~

The last command is an optional visual check on systems with local-file
support in `man`. Inspect the synopsis, examples and wrapping at the
terminal width used by operators.

For a coverage failure, compare the help constant with the corresponding
parser and manual. A new subcommand may need changes in all three.
For a packaging failure, check the section directory, filename, compression
and every manifest named by the failing subtest. DEB stages compressed
pages under `usr/share/man`. The RPM builder stages plain pages there
before distribution processing. macOS stages plain pages under
`usr/local/share/man`.

## Reproduce a distribution source archive

The project preview installers and the distribution review recipes are
versioned separately. Both historical 0.1.0 review snapshots have three
manuals. A checkout with the complete companion set exports six. A partial
set is an error. To inspect the committed source with Python 3.11 or later,
Git and tar, use a fresh output directory for each revision.

~~~sh
out=$(mktemp -d)
python3 tools/distro-source.py --revision HEAD --output-dir "$out"
tar -tzf "$out"/linkwise-*.tar.gz | grep '/docs/man/'
~~~

The exporter reads the selected Git tree, ignoring uncommitted files.
For the current distribution recipes use the first field of
[the Debian pin](../../debian/upstream/snapshot) or the commit macro in
[the Fedora spec](../../packaging/fedora/linkwise-modem.spec) in place of
`HEAD`. Fetch the commit first in a shallow checkout. Compare the printed
digest with the Debian pin or the corresponding entry in
[Fedora's checksum file](../../packaging/fedora/sources.sha256).

## Limits

The source checks recognize the current literal Rust dispatch and roff
conventions. Changes to parser structure, generated help or macro formatting
may require updating the extractors. A passing test confirms name coverage
only. Review argument order, defaults, feature availability, security claims
and examples against the implementation. The suite checks the English
manuals and the translation input list. It does not validate translated
prose or reproduce a package installation. Keep the native package smoke
tests and interactive client tests in the release workflow.
