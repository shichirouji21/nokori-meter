import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import preflight
from common import Refused


class Versions(unittest.TestCase):
    """The checkout that these tests are in, copied, with one stale place at a time."""

    ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../.."))

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.copy = os.path.join(d.name, "copy")
        shutil.copytree(self.ROOT, self.copy, ignore=shutil.ignore_patterns(".git", "dist-newstyle", "result*", "scripts"))
        self.version = preflight.package.declared_version(self.copy)
        notes = ".github/scripts/release/README.md"
        os.makedirs(os.path.dirname(os.path.join(self.copy, notes)))
        shutil.copy(os.path.join(self.ROOT, notes), os.path.join(self.copy, notes))

    def edit(self, name, change):
        path = os.path.join(self.copy, name)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        changed = change(text)
        self.assertNotEqual(changed, text, "the fault was not planted in %s" % name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(changed)

    def test_the_checkout_agrees_with_itself(self):
        preflight.check_versions(self.copy, self.version)

    def test_one_stale_place_is_found_and_named(self):
        old = lambda text: text.replace(self.version, "0.9.9", 1)
        places = dict({name: old for name in preflight.EXPECTATIONS}, **{
            "docs/releasing.md": lambda t: t.replace("--repo shichirouji21/nokori-meter --tag v" + self.version, "--repo shichirouji21/nokori-meter --tag v0.9.9"),
            ".github/scripts/release/README.md": lambda t: t.replace("--tag v" + self.version, "--tag v0.9.9", 1),
            "README.md": old, "docs/installation.md": lambda t: t.replace("version=" + self.version, "version=0.9.9"), "CHANGELOG.md": lambda t: t.replace("## " + self.version, "## 0.9.9"),
            "nix/package.nix": lambda t: t.replace("inherit version src;", 'version = "%s"; inherit src;' % self.version), "src/Nokori/Version.hs": lambda t: t.replace("showVersion Paths.version", '"%s"' % self.version),
            "src/Nokori/Provider/Codex.hs": lambda t: t + '\n-- nokori-meter/%s\n' % self.version, "test/Test/Process.hs": lambda t: t + '\n-- nokori %s\n' % self.version,
            "nokori-meter.cabal": lambda t: t.replace("version:            " + self.version, "version:            0.9.9")})
        for name, change in places.items():
            with self.subTest(name):
                with open(os.path.join(self.copy, name), encoding="utf-8") as f:
                    held = f.read()
                self.edit(name, change)
                with self.assertRaises(Refused):
                    preflight.check_versions(self.copy, self.version)
                with open(os.path.join(self.copy, name), "w", encoding="utf-8") as f:
                    f.write(held)


    def test_each_command_of_the_procedure_counts_and_not_its_history(self):
        for old in ("$HOME/nokori-meter-release-v%s", "refs/tags/v%s", "--tag v%s \\"):
            with self.subTest(old):
                self.edit("docs/releasing.md", lambda t: t.replace(old % self.version, old % "0.9.9", 1))
                with self.assertRaises(Refused) as e:
                    preflight.check_versions(self.copy, self.version)
                self.assertIn("the commands in docs/releasing.md are for the version 0.9.9, " + self.version, str(e.exception))
                self.edit("docs/releasing.md", lambda t: t.replace("0.9.9", self.version))
        self.edit("docs/releasing.md", lambda t: t + "\nUntil v0.1.0 this was another page.\n")
        preflight.check_versions(self.copy, self.version)


class Building(unittest.TestCase):
    """What is built has its answers and its lock compared first. Only a release that is public already goes without."""

    def looked_at(self, *more):
        """What the command of the workflow looks at, for the checkout that these tests are in."""
        seen, root = [], Versions.ROOT
        with mock.patch.object(preflight.scan, "check_recorded", lambda *_a: seen.append("answers")), mock.patch.object(preflight.lock, "read_lock", lambda *_a: seen.append("lock")), \
                mock.patch.object(preflight.package, "relinking", lambda *_a: seen.append("relinking")), mock.patch.object(sys, "argv", ["preflight.py", "source", root, "", *more]), contextlib.redirect_stdout(io.StringIO()) as out:
            preflight.main()
        self.assertRegex(out.getvalue(), r"^release_tag=v\d+\.\d+\.\d+\n$")
        return seen

    def test_only_a_published_source_goes_without_its_answers(self):
        self.assertEqual(self.looked_at(), ["lock", "answers", "relinking"])
        self.assertEqual(self.looked_at("published"), [])
        for more in (("Published",), ("",), ("published", "x"), ("--published",)):
            with self.subTest(more), self.assertRaises(SystemExit):
                self.looked_at(*more)

    def test_an_input_that_nobody_read_ends_it(self):
        with mock.patch.object(preflight.scan.pins, "GMP_SHA256", "0" * 64):
            with self.assertRaises(Refused):
                preflight.check_source(Versions.ROOT, "")
            preflight.check_source(Versions.ROOT, "", building=False)


class Notes(unittest.TestCase):
    TEXT = "# Changelog\n\n## Unreleased\n\n## 1.0.1\n\nFirst.\n\n### Added\n\n- x\n\n## 0.1.0\n\nOld.\n"

    def test_takes_one_section(self):
        self.assertEqual(preflight.changelog_section(self.TEXT, "1.0.1"), "First.\n\n### Added\n\n- x\n")

    def test_refuses_a_section_that_is_missing_empty_or_there_twice(self):
        for text, version in ((self.TEXT, "1.0.2"), (self.TEXT, "1.0"), (self.TEXT, "Unreleased"), (self.TEXT + "## 1.0.1\n\nx\n", "1.0.1"), (self.TEXT.replace("## 1.0.1", "## 1.0.1 (unreleased)"), "1.0.1")):
            with self.subTest(version), self.assertRaises(Refused):
                preflight.changelog_section(text, version)


if __name__ == "__main__":
    unittest.main()
