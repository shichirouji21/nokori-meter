"""What a run is for, and how little of it comes from the commit that a verification starts on."""

import ast
import os
import unittest

import decide
import github
import publish
from common import Refused, read_text

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEAD, TAGGED, OTHER, KEPT = "a" * 40, "b" * 40, "c" * 40, "d" * 64
REAL = "shichirouji21/nokori-meter"
NOTHING = dict(event="workflow_dispatch", repository=REAL, ref="refs/heads/main", sha=HEAD, default_branch="main", pr_sha="", pr_repo="", action="", tag="", source="", tooling="", manifest="", release_id="", request="", waive_age=False)
ATTACH = dict(action="build-and-attach", tag="v1.0.1", source=TAGGED, tooling=HEAD, release_id="123")
VERIFY = dict(action="verify-published", ref="refs/tags/v1.0.1", sha=TAGGED, tag="v1.0.1", source=TAGGED, tooling=TAGGED, manifest=KEPT)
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
        return decide.decide(given, commit_of_tag)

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
        self.assertEqual((d["mode"], d["source_sha"], d["tooling_sha"], d["waive_age"]), ("verify-published", TAGGED, TAGGED, ""))
        # The scripts that the record names; the workflow asks afterwards whether they follow from the tag.
        self.assertEqual(self.decide(VERIFY, dict(tooling=OTHER))["tooling_sha"], OTHER)

    def test_refuses_other_places_and_commits(self):
        elsewhere = {"build-and-attach": [dict(ref="refs/tags/v1.0.1"), dict(tooling=OTHER)],
                     "verify-published": [dict(ref="refs/heads/main"), dict(ref="refs/heads/v1.0.1"), dict(ref="refs/tags/v1.0.2"), dict(sha=OTHER), dict(sha=HEAD, tooling=HEAD), dict(tooling="v1.0.1"), dict(tooling=OTHER[:12])]}
        for base in (ATTACH, VERIFY):
            for more in elsewhere[base["action"]] + [dict(ref="refs/heads/other"), dict(ref="refs/heads/main2"), dict(source=OTHER), dict(source=""), dict(source=TAGGED[:12]),
                         dict(tooling=""), dict(tag=""), dict(tag="v1.0.2"), dict(tag="1.0.1"), dict(tag="v1.0"), dict(tag="v1.0.1-rc1"), dict(tag="main"), dict(event="push"), dict(event="schedule"), dict(event="pull_request_target")]:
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
        self.assertIs(decide.read({"INPUT_WAIVE_AGE": "true"})["waive_age"], True)
        self.assertIs(decide.read({"INPUT_WAIVE_AGE": "false"})["waive_age"], False)
        self.assertIs(decide.read({})["waive_age"], False)
        with self.assertRaises(Refused):
            decide.read({"INPUT_WAIVE_AGE": "yes"})


class Tagged(unittest.TestCase):
    """What runs from the tag cannot be corrected for that release, so it is named, and it stays small."""

    def test_the_list_is_what_the_deciding_step_imports(self):
        seen, waiting = set(), ["decide"]
        while waiting:
            name = waiting.pop()
            if name in seen:
                continue
            seen.add(name)
            # At the top of a module. What a function imports when it is called is not loaded by this step.
            for node in ast.parse(read_text(os.path.join(HERE, name + ".py"))).body:
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module] if isinstance(node, ast.ImportFrom) else []
                waiting += [n for n in names if os.path.exists(os.path.join(HERE, n + ".py"))]
        self.assertEqual(set(publish.TAGGED), {github.WORKFLOW} | {".github/scripts/release/%s.py" % n for n in seen})

    def test_the_deciding_step_needs_no_other_file(self):
        import shutil
        import subprocess
        import sys
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            for path in publish.TAGGED[1:]:
                shutil.copy(os.path.join(HERE, os.path.basename(path)), d)
            env = {"PATH": "/usr/bin:/bin", "GITHUB_EVENT_NAME": "pull_request", "GITHUB_REPOSITORY": "o/r", "PR_HEAD_SHA": OTHER, "PR_HEAD_REPO": "o/r"}
            p = subprocess.run([sys.executable, "-B", os.path.join(d, "decide.py")], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual((p.returncode, p.stderr), (0, b""))
            self.assertIn(b"tooling_sha=" + OTHER.encode(), p.stdout)


if __name__ == "__main__":
    unittest.main()
