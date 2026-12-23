import unittest

import preflight
from common import Refused

HEAD, TAGGED, OTHER, KEPT = "a" * 40, "b" * 40, "c" * 40, "d" * 64
REAL = "shichirouji21/nokori-meter"
NOTHING = dict(event="workflow_dispatch", repository=REAL, ref="refs/heads/main", sha=HEAD, default_branch="main", pr_sha="", pr_repo="", action="", tag="", source="", tooling="", manifest="", waive_age=False)
ATTACH = dict(action="build-and-attach", tag="v1.0.0", source=TAGGED, tooling=HEAD)
VERIFY = dict(action="verify-published", tag="v1.0.0", source=TAGGED, tooling=HEAD, manifest=KEPT)
PULL = dict(event="pull_request", ref="refs/pull/2/merge", pr_sha=OTHER, pr_repo="somebody/nokori-meter")


class Decide(unittest.TestCase):
    def decide(self, *changes, tags={"v1.0.0": TAGGED}):
        given = dict(NOTHING)
        for c in changes:
            given.update(c)

        def commit_of_tag(tag):
            if tag not in tags:
                raise Refused("no tag")
            return tags[tag]
        return preflight.decide(given, commit_of_tag)

    def test_a_pull_request_builds_its_own_head_and_not_the_merge(self):
        d = self.decide(PULL)
        self.assertEqual((d["mode"], d["state"], d["source_sha"], d["source_repo"], d["tooling_sha"], d["tooling_repo"]), ("build", "candidate", OTHER, "somebody/nokori-meter", OTHER, "somebody/nokori-meter"))

    def test_a_pull_request_cannot_ask_for_more(self):
        for more in (dict(action="build-and-attach"), dict(tag="v1.0.0"), dict(manifest=KEPT), dict(waive_age=True), dict(pr_sha=""), dict(pr_sha="main"), dict(pr_repo="")):
            with self.subTest(more), self.assertRaises(Refused):
                self.decide(PULL, more)

    def test_build(self):
        d = self.decide(dict(action="build", ref="refs/heads/some-branch"))
        self.assertEqual((d["mode"], d["state"], d["source_sha"], d["tooling_sha"]), ("build", "candidate", HEAD, HEAD))
        d = self.decide(dict(action="build", tag="v1.0.0"))
        self.assertEqual((d["state"], d["source_sha"], d["tooling_sha"]), ("tagged", TAGGED, HEAD))

    def test_attach_and_verify(self):
        d = self.decide(ATTACH)
        self.assertEqual((d["mode"], d["state"], d["source_sha"], d["tooling_sha"]), ("build-and-attach", "tagged", TAGGED, HEAD))
        d = self.decide(VERIFY)
        self.assertEqual((d["mode"], d["source_sha"], d["waive_age"]), ("verify-published", TAGGED, ""))

    def test_refuses_other_places_and_commits(self):
        for base in (ATTACH, VERIFY):
            for more in (dict(ref="refs/heads/other"), dict(ref="refs/tags/v1.0.0"), dict(ref="refs/heads/main2"), dict(source=OTHER), dict(source=""), dict(source=TAGGED[:12]), dict(tooling=OTHER),
                         dict(tooling=""), dict(tag=""), dict(tag="v1.0.1"), dict(tag="1.0.0"), dict(tag="v1.0"), dict(tag="v1.0.0-rc1"), dict(tag="main"), dict(event="push"), dict(event="schedule"), dict(event="pull_request_target")):
                with self.subTest(action=base["action"], more=more), self.assertRaises(Refused):
                    self.decide(base, more)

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


class Notes(unittest.TestCase):
    TEXT = "# Changelog\n\n## Unreleased\n\n## 1.0.0\n\nFirst.\n\n### Added\n\n- x\n\n## 0.1.0\n\nOld.\n"

    def test_takes_one_section(self):
        self.assertEqual(preflight.changelog_section(self.TEXT, "1.0.0"), "First.\n\n### Added\n\n- x\n")

    def test_refuses_a_section_that_is_missing_empty_or_there_twice(self):
        for text, version in ((self.TEXT, "1.0.1"), (self.TEXT, "1.0"), (self.TEXT, "Unreleased"), (self.TEXT + "## 1.0.0\n\nx\n", "1.0.0"), (self.TEXT.replace("## 1.0.0", "## 1.0.0 (unreleased)"), "1.0.0")):
            with self.subTest(version), self.assertRaises(Refused):
                preflight.changelog_section(text, version)


if __name__ == "__main__":
    unittest.main()
