#!/usr/bin/env python3
"""Offline checks for the Linkwise CLI manuals. See docs/testing/manuals.md."""
import ast
import gzip
import os
from pathlib import Path
import re
import runpy
import shutil
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
MAN = ROOT / "docs/man"
CLI = "linkwise.1"
CHAT = "linkwise-chat.1"
MAIL = "linkwise-mail.1"
PKI = "linkwise-pki.1"
MODEM = "linkwise-modemd.8"
STATION = "linkwise-station.5"
PAGES = {CLI, CHAT, MAIL, PKI, MODEM, STATION}
MAN_PATHS = {f"man{page[-1]}/{page}" for page in PAGES}
# The two distribution review recipes build independently pinned 0.1.0 snapshots.
PINNED_PAGES = {CLI, MODEM, STATION}
PINNED_PATHS = {f"man{page[-1]}/{page}" for page in PINNED_PAGES}
LINKWISE_ENV = re.compile(r"\bLINKWISE_[A-Z0-9_]+\b")
OPTION = re.compile(r"(?<![\w-])(?:--[A-Za-z0-9][A-Za-z0-9_-]*|-[A-Za-z])(?![\w-])")
PAGE = r"linkwise(?:-[a-z0-9-]+)?\.\d"
MAN_PATH = rf"man\d/{PAGE}"


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def rust(path):
    # CLI dispatch and help precede the unit-test modules in these files.
    return read(Path("rust/src") / path).partition("#[cfg(test)]")[0]


def help_text(path, name="USAGE"):
    match = re.search(rf'\bconst {name}:\s*&str\s*=\s*"((?:[^"\\]|\\.)*)";', rust(path))
    if not match:
        raise AssertionError(f"cannot locate {name} in {path}")
    return match[1]


def dispatch_names():
    """Collect literal command names in the current Rust dispatch forms."""
    main = rust("main.rs")

    def comparisons(source):
        return set(re.findall(r'\b(?:command|check|args\[1\]) [!=]= "([a-z][\w-]*)"', source))

    def variants(source):
        groups = re.findall(r'Some\(("[a-z][\w-]*"(?:\s*\|\s*"[\w-]+")*)\)', source)
        return {name for group in groups for name in re.findall(r'"([\w-]+)"', group)}

    return {
        "linkwise": variants(main) | set(re.findall(r'\barg == "([a-z][\w-]*)"', main)),
        "linkwise pki": comparisons(main) | comparisons(rust("pki/trust.rs")),
        "linkwise qsl": comparisons(rust("qsl.rs")),
        "linkwise mail": comparisons(rust("mail_cli.rs")) | variants(rust("pki_mail.rs")),
        "linkwise secure": variants(rust("secure_cli.rs")),
    }


def page_text(page):
    text = read(MAN / page).replace(r"\-", "-")
    return re.sub(r"\\f[BIRP]", "", text)


def section(page, name):
    text = page_text(page)
    match = re.search(rf'^\.SH "{name}"$|^\.SH {name}$', text, re.M)
    if not match:
        raise AssertionError(f"{page} lacks {name}")
    return text[match.end():].split("\n.SH ", 1)[0].strip()


def synopsis_commands(page, prefix):
    """Read the first word or braced alternatives after a command prefix."""
    commands = set()
    for entry in re.split(r"^\.(?:br|PP)$", section(page, "SYNOPSIS"), flags=re.M):
        plain = re.sub(r"^\.[A-Z]+\s+", "", entry, flags=re.M).replace('"', "")
        words = " ".join(plain.split())
        match = re.match(re.escape(prefix) + r" (?:\{ ([^}]+) \}|([a-z][\w-]*))", words)
        if match:
            choices = (match[1] or match[2]).split("|")
            commands.update(c.strip() for c in choices if not c.strip().startswith("-"))
    return commands


class ManualTests(unittest.TestCase):
    def assert_options(self, page, expected):
        documented = set(OPTION.findall(section(page, "SYNOPSIS")))
        missing = sorted(expected - documented)
        self.assertFalse(missing, f"{page} synopsis omits {missing}")

    def test_titles_and_cross_references(self):
        self.assertEqual({path.name for path in MAN.iterdir() if path.is_file()}, PAGES)
        for page in sorted(PAGES):
            with self.subTest(page=page):
                title, number = page.split(".")
                self.assertRegex(page_text(page), rf"^\.TH {title.upper()} {number} ")
                self.assertRegex(section(page, "NAME"), rf"^{title} - \S")
                self.assertTrue(section(page, "SYNOPSIS"))
                self.assertTrue(section(page, "DESCRIPTION"))
                # Alternating-font macros join unquoted arguments without spaces.
                self.assertNotRegex(page_text(page), r'(?m)^\.(?:BR|IR|RB|RI|IB|BI) [^"\n]* \. [A-Z][a-z]')
                links = re.findall(r"\b(linkwise(?:-[a-z0-9-]+)?)\s*\((\d)\)",
                                   section(page, "SEE ALSO"))
                linked = {f"{name}.{n}" for name, n in links}
                self.assertFalse(linked - (PAGES - {page}), linked)
                if page == CLI:
                    self.assertEqual(linked, PAGES - {CLI})
                else:
                    self.assertIn(CLI, linked)
                if page == CHAT:
                    self.assertLessEqual({PKI, MODEM, STATION}, linked)
                if page in (MODEM, STATION):
                    self.assertIn(STATION if page == MODEM else MODEM, linked)

    def test_commands(self):
        usage = help_text("main.rs") + "\n" + help_text("qsl.rs")
        dispatch = dispatch_names()
        for prefix, page in (("linkwise", CLI), ("linkwise pki", PKI), ("linkwise qsl", PKI),
                             ("linkwise secure", CLI), ("linkwise mail", MAIL)):
            with self.subTest(command=prefix):
                groups = re.findall(rf"^ +{prefix} ([a-z][a-z0-9|-]*)", usage, re.M)
                expected = {name for group in groups for name in group.split("|")}
                self.assertTrue(expected)
                self.assertEqual(dispatch[prefix], expected, f"{prefix} parser and help disagree")
                self.assertEqual(synopsis_commands(page, prefix), expected)
        self.assertRegex(section(PKI, "SYNOPSIS"), r"fingerprint\s+\.BR ca \| cert\b")

    def test_setup_actions(self):
        prefix = "linkwise pki setup"
        actions = synopsis_commands(PKI, prefix)
        self.assertLessEqual({"demo", "request", "import", "inspect", "enroll"}, actions)
        dispatch = set(re.findall(r'^\s*\["([a-z][\w-]*)"(?:,|\])', rust("pki/setup.rs"), re.M))
        self.assertEqual(actions, dispatch)
        # Check complete operand lists, including optional and repeated parameters.
        usage = set()
        for line in help_text("pki/setup.rs").splitlines():
            command = re.split(r" {2,}", line.strip(), maxsplit=1)[0]
            if re.match(prefix + r" [a-z]", command):
                usage.add(command)
        manual = set()
        for entry in re.split(r"^\.(?:br|PP)$", section(PKI, "SYNOPSIS"), flags=re.M):
            plain = re.sub(r"^\.[A-Z]+\s+", "", entry, flags=re.M).replace('"', "")
            form = " ".join(plain.split()).replace("[ ", "[").replace(" ]", "]")
            if re.match(prefix + r" [a-z]", form):
                manual.add(form)
        self.assertEqual(manual, usage)
        self.assertIn(prefix, section(CLI, "SYNOPSIS"))
        self.assertIn(prefix, section(CHAT, "AUTHENTICATED CHAT"))
        for os_name in ("ubuntu", "fedora", "macos", "windows"):
            self.assertIn("encrypted-chat.md#guided-setup", read(f"docs/install/{os_name}.md"))

    def test_options(self):
        # Include parser-only options such as strict bandwidth and Windows service.
        files = {
            CLI: ("main.rs", "session_cli.rs", "frame_cli.rs", "secure_cli.rs"),
            CHAT: ("chat_cli.rs", "chat_cli/varac.rs"),
            MAIL: ("mail_cli.rs", "pki_mail.rs"),
            PKI: ("qsl.rs", "pki/setup.rs"),
            MODEM: ("bin/linkwise-modemd.rs", "bin/linkwise-modemd/virtual_host.rs"),
        }
        for page, paths in files.items():
            with self.subTest(page=page):
                literals = re.findall(r'"(--?[A-Za-z0-9_-]+)"', "\n".join(map(rust, paths)))
                flags = {flag for flag in literals if OPTION.fullmatch(flag)}
                self.assertTrue(flags)
                self.assert_options(page, flags)
        for page in (CLI, CHAT):
            self.assertRegex(page_text(page), r"(?m)^\.B[R]? --(?: |$)")
        for page, path, name in ((PKI, "qsl.rs", "USAGE"), (MODEM, "bin/linkwise-modemd.rs", "USAGE"),
                                 (CHAT, "chat_cli.rs", "HELP"), (CHAT, "chat_cli/varac.rs", "HELP")):
            expected = set(OPTION.findall(help_text(path, name)))
            self.assert_options(page, expected)
        for line in help_text("main.rs").splitlines():
            words = line.split()
            if words[:1] == ["linkwise"] and len(words) > 1:
                page = {"chat": CHAT, "qsl": PKI, "pki": PKI, "mail": MAIL}.get(words[1], CLI)
                self.assert_options(page, set(OPTION.findall(line)))

    def test_terminal_commands(self):
        text = page_text(CHAT)
        for path in ("chat_cli.rs", "chat_cli/varac.rs"):
            pattern = r"^ +(/[a-z-]+(?: (?:[a-z|]+|--[a-z-]+|\d+))?)\b"
            help_commands = set(re.findall(pattern, help_text(path, "HELP"), re.M))
            self.assertIn("/connect", help_commands)
            commands = help_commands | set(re.findall(r'"(/[a-z-]+)"', rust(path)))
            for command in sorted(commands):
                with self.subTest(command=command):
                    self.assertRegex(text, rf"(?m)^\.TP\n\.BI? \"?{re.escape(command)}(?![\w-])")

    def test_environment(self):
        self.assertLessEqual(set(LINKWISE_ENV.findall(help_text("main.rs"))),
                             set(LINKWISE_ENV.findall(page_text(CLI))))
        for page, source in ((MAIL, "mail_cli.rs"), (CHAT, "chat_cli.rs"),
                             (PKI, "pki/trust.rs"), (MODEM, "bin/linkwise-modemd/station.rs")):
            with self.subTest(page=page):
                self.assertLessEqual(set(LINKWISE_ENV.findall(rust(source))),
                                     set(LINKWISE_ENV.findall(page_text(page))))
        names = set()
        for path in (ROOT / "rust/src").rglob("*.rs"):
            names.update(LINKWISE_ENV.findall(read(path)))
        names -= {"LINKWISE_BW500_FIXTURES", "LINKWISE_WIDE_TONE_FIXTURE"}
        documented = set(LINKWISE_ENV.findall("\n".join(page_text(p) for p in PAGES)))
        self.assertEqual(names, documented)

    def test_package_destinations(self):
        # Check the calls in each installer without running a package build.
        tree = ast.parse(read("tools/package-modem.py"))
        calls = {}
        for function in tree.body:
            if not isinstance(function, ast.FunctionDef):
                continue
            for call in ast.walk(function):
                if (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                        and call.func.id == "stage_man_pages"):
                    self.assertNotIn(function.name, calls)
                    root = call.args[0]
                    self.assertIsInstance(root, ast.BinOp)
                    self.assertIsInstance(root.op, ast.Div)
                    self.assertIsInstance(root.left, ast.Name)
                    self.assertEqual(root.left.id, "payload")
                    options = {kw.arg: ast.literal_eval(kw.value) for kw in call.keywords}
                    calls[function.name] = (ast.literal_eval(root.right),
                                            options.get("compress", False))
        self.assertEqual(calls, {
            "build_deb": ("usr/share/man", True),
            "build_rpm": ("usr/share/man", False),
            "build_pkg": ("usr/local/share/man", False),
        })

    def test_stage_man_pages(self):
        with patch.object(sys, "path", [str(ROOT / "tools"), *sys.path]):
            stage = runpy.run_path(str(ROOT / "tools/package-modem.py"))["stage_man_pages"]
        for compressed in (False, True):
            with self.subTest(compressed=compressed), TemporaryDirectory() as directory:
                root = Path(directory)
                stage(root, compress=compressed)
                suffix = ".gz" if compressed else ""
                expected = {path + suffix for path in MAN_PATHS}
                self.assertEqual({p.relative_to(root).as_posix() for p in root.rglob("*")
                                  if p.is_file()}, expected)
                for path in sorted(MAN_PATHS):
                    target = root / (path + suffix)
                    self.assertFalse(target.is_symlink())
                    if os.name == "posix":
                        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o644)
                    data = target.read_bytes()
                    if compressed:
                        self.assertEqual(data[4:8], bytes(4), target)
                        data = gzip.decompress(data)
                    self.assertEqual(data, (MAN / Path(path).name).read_bytes(), target)

    def test_distribution_manifests(self):
        localized = re.search(r"export const manuals = \[([^]]+)]", read("docs/i18n/manuals.mjs"))
        self.assertIsNotNone(localized)
        self.assertCountEqual(re.findall(PAGE, re.sub(r"//.*", "", localized[1])), PAGES)
        checks = [
            ("debian/linkwise-modem.manpages", rf"^docs/man/({PAGE})$", PINNED_PAGES),
            ("tools/distro-source.py", rf'"docs/man/({PAGE})"', PAGES),
            ("debian/tests/modem", MAN_PATH, PINNED_PATHS),
            ("tools/smoke-test-package.py", rf'"({MAN_PATH})"', MAN_PATHS),
            (".github/workflows/debian-source.yml",
             rf"path-include=/usr/share/man/({MAN_PATH})\.gz", PINNED_PATHS),
            ("packaging/linkwise-modem.spec",
             rf'^install .*/payload/usr/share/man/({MAN_PATH})".*%\{{_mandir\}}/\1"$', MAN_PATHS),
        ]
        for spec, paths in (("packaging/linkwise-modem.spec", MAN_PATHS),
                            ("packaging/fedora/linkwise-modem.spec", PINNED_PATHS)):
            checks.append((spec, rf"^%\{{_mandir\}}/({MAN_PATH})\*$", paths))
        for path, pattern, expected in checks:
            with self.subTest(path=path, pattern=pattern):
                text = re.sub(r"^[ \t]*#.*", "", read(path), flags=re.M)
                self.assertCountEqual(re.findall(pattern, text, re.M), expected)

    def render(self, *command):
        if not shutil.which(command[0]):
            self.skipTest(f"{command[0]} unavailable")
        for page in sorted(PAGES):
            with self.subTest(page=page):
                run = subprocess.run([*command, str(MAN / page)], capture_output=True, timeout=20)
                self.assertEqual(run.returncode, 0, run.stderr.decode(errors="replace"))
                self.assertFalse(run.stderr, run.stderr.decode(errors="replace"))
                self.assertTrue(run.stdout.strip())

    def test_groff(self):
        self.render("groff", "-mandoc", "-Tutf8", "-ww")

    def test_mandoc(self):
        self.render("mandoc", "-Tutf8", "-Werror")


if __name__ == "__main__":
    unittest.main()
