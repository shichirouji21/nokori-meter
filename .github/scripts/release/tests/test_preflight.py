import os
import shutil
import tempfile
import unittest

import github
import preflight
from common import Refused

HEAD, TAGGED, OTHER, KEPT = "a" * 40, "b" * 40, "c" * 40, "d" * 64
REAL = "shichirouji21/nokori-meter"
NOTHING = dict(event="workflow_dispatch", repository=REAL, ref="refs/heads/main", sha=HEAD, default_branch="main", pr_sha="", pr_repo="", action="", tag="", source="", tooling="", manifest="", release_id="", request="", waive_age=False)
ATTACH = dict(action="build-and-attach", tag="v1.0.1", source=TAGGED, tooling=HEAD, release_id="123")
VERIFY = dict(action="verify-published", tag="v1.0.1", source=TAGGED, tooling=HEAD, manifest=KEPT)
PULL = dict(event="pull_request", ref="refs/pull/2/merge", pr_sha=OTHER, pr_repo="somebody/nokori-meter")


class Decide(unittest.TestCase):
    def decide(self, *changes, tags={"v1.0.1": TAGGED}):
        given = dict(NOTHING)
        for c in changes:
            given.update(c)
        if given["action"] in ("build-and-attach", "verify-published") and not any("request" in c for c in changes):
            given["request"] = self.request(given)

        def commit_of_tag(tag):
            if tag not in tags:
                raise Refused("no tag")
            return tags[tag]
        return preflight.decide(given, commit_of_tag)

    def request(self, given):
        inputs = [given[k] for k in ("action", "tag", "source", "tooling", "release_id", "manifest")] + ["true" if given["waive_age"] else "false"]
        return github.request_of("0123abcd", dict(zip(github.INPUTS, inputs)))

    def test_a_request_stands_for_its_inputs_only(self):
        for base in (ATTACH, VERIFY):
            right = self.request(dict(NOTHING, **base))
            self.decide(base, dict(request=right))
            wrong = ["", right[:-1], right.upper(), "0123abce" + right[8:], self.request(dict(NOTHING, **ATTACH, **{})) if base is VERIFY else self.request(dict(NOTHING, **VERIFY))]
            for request in wrong:
                with self.subTest(action=base["action"], request=request), self.assertRaises(Refused):
                    self.decide(base, dict(request=request))
        # The same name of a run, but another draft, manifest or waiver behind it.
        for base, other in ((ATTACH, dict(release_id="124")), (VERIFY, dict(manifest="e" * 64)), (VERIFY, dict(waive_age=True, repository="o/rehearsal"))):
            with self.subTest(other), self.assertRaises(Refused) as e:
                self.decide(base, other, dict(request=self.request(dict(NOTHING, **base))))
            self.assertIn("was not made for these inputs", str(e.exception))

    def test_a_pull_request_builds_its_own_head_and_not_the_merge(self):
        d = self.decide(PULL)
        self.assertEqual((d["mode"], d["state"], d["source_sha"], d["source_repo"], d["tooling_sha"], d["tooling_repo"]), ("build", "candidate", OTHER, "somebody/nokori-meter", OTHER, "somebody/nokori-meter"))

    def test_a_pull_request_cannot_ask_for_more(self):
        for more in (dict(action="build-and-attach"), dict(tag="v1.0.1"), dict(manifest=KEPT), dict(release_id="1"), dict(waive_age=True), dict(pr_sha=""), dict(pr_sha="main"), dict(pr_repo="")):
            with self.subTest(more), self.assertRaises(Refused):
                self.decide(PULL, more)

    def test_build(self):
        d = self.decide(dict(action="build", ref="refs/heads/some-branch"))
        self.assertEqual((d["mode"], d["state"], d["source_sha"], d["tooling_sha"]), ("build", "candidate", HEAD, HEAD))
        d = self.decide(dict(action="build", tag="v1.0.1"))
        self.assertEqual((d["state"], d["source_sha"], d["tooling_sha"]), ("tagged", TAGGED, HEAD))

    def test_attach_and_verify(self):
        d = self.decide(ATTACH)
        self.assertEqual((d["mode"], d["state"], d["source_sha"], d["tooling_sha"]), ("build-and-attach", "tagged", TAGGED, HEAD))
        d = self.decide(VERIFY)
        self.assertEqual((d["mode"], d["source_sha"], d["waive_age"]), ("verify-published", TAGGED, ""))

    def test_refuses_other_places_and_commits(self):
        for base in (ATTACH, VERIFY):
            for more in (dict(ref="refs/heads/other"), dict(ref="refs/tags/v1.0.1"), dict(ref="refs/heads/main2"), dict(source=OTHER), dict(source=""), dict(source=TAGGED[:12]), dict(tooling=OTHER),
                         dict(tooling=""), dict(tag=""), dict(tag="v1.0.2"), dict(tag="1.0.1"), dict(tag="v1.0"), dict(tag="v1.0.1-rc1"), dict(tag="main"), dict(event="push"), dict(event="schedule"), dict(event="pull_request_target")):
                with self.subTest(action=base["action"], more=more), self.assertRaises(Refused):
                    self.decide(base, more)

    def test_attach_needs_the_number_of_the_draft(self):
        for number in ("", "0", "12x", "-1", "1 2", "latest"):
            with self.subTest(number), self.assertRaises(Refused):
                self.decide(ATTACH, dict(release_id=number))
        for base in (VERIFY, dict(action="build")):
            with self.subTest(base["action"]), self.assertRaises(Refused):
                self.decide(base, dict(release_id="123"))

    def test_verify_needs_the_kept_checksum(self):
        for manifest in ("", KEPT[:-1], KEPT.upper(), "x" * 64):
            with self.subTest(manifest), self.assertRaises(Refused):
                self.decide(VERIFY, dict(manifest=manifest))

    def test_inputs_of_another_mode_are_refused(self):
        for more in (dict(manifest=KEPT), dict(waive_age=True), dict(action=""), dict(action="publish")):
            with self.subTest(more), self.assertRaises(Refused):
                self.decide(ATTACH, more)

    def test_the_age_limit_is_waived_in_a_rehearsal_only(self):
        self.assertEqual(self.decide(VERIFY, dict(waive_age=True, repository="shichirouji21/nokori-meter-rehearsal-x"))["waive_age"], "yes")
        with self.assertRaises(Refused):
            self.decide(VERIFY, dict(waive_age=True))

    def test_reads_the_steps_variables(self):
        self.assertIs(preflight.read({"INPUT_WAIVE_AGE": "true"})["waive_age"], True)
        self.assertIs(preflight.read({"INPUT_WAIVE_AGE": "false"})["waive_age"], False)
        self.assertIs(preflight.read({})["waive_age"], False)
        with self.assertRaises(Refused):
            preflight.read({"INPUT_WAIVE_AGE": "yes"})


class Versions(unittest.TestCase):
    """The checkout that these tests are in, copied, with one stale place at a time."""

    ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../.."))

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.copy = os.path.join(d.name, "copy")
        shutil.copytree(self.ROOT, self.copy, ignore=shutil.ignore_patterns(".git", "dist-newstyle", "result*", "scripts"))
        self.version = preflight.package.declared_version(self.copy)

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
