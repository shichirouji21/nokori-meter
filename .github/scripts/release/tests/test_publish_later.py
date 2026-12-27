"""publish.py with corrected scripts, and after the publication: a verification asks neither where main is nor which
release is the latest."""

import json
import os
import unittest
from unittest import mock

import publish
import published
from common import sha256_file, write_text
from publisher import Case, TAG, git

AGREED = ("--decision", "the owner, today, these scripts")


class Tooling(Case):
    def later(self):
        write_text(self.w.clone + "/script", "corrected")
        self.w.hub.main = self.w.another("scripts")
        return self.w.hub.main

    def test_corrected_scripts_build_the_same_source(self):
        self.up_to("build")
        self.refuses("tooling", "--commit", "b" * 40, *AGREED, says="is not finished")
        self.w.finish_build("failure")
        self.do("wait", code=1)
        self.refuses("tooling", "--commit", self.w.commit, *AGREED, says="nothing to change")
        new = self.later()
        self.refuses("build")
        self.refuses("tooling", "--commit", "b" * 40, *AGREED)
        for said in ((), ("--decision", ""), ("--decision", publish.PLACEHOLDER)):
            self.refuses("tooling", "--commit", new, *said, says="who agreed to the scripts of this commit")
        self.assertEqual(self.w.held("tooling"), self.w.commit)
        self.do("tooling", "--commit", new, *AGREED)
        self.assertEqual(self.w.held("tooling decision"), AGREED[1])
        self.do("build")
        self.assertEqual([self.w.held("run")["inputs"][k] for k in ("expected_source_sha", "expected_tooling_sha")], [self.w.commit, new])
        self.w.finish_build()
        for step, more in (("wait", ()), ("keep", ()), ("inspect", ()), ("publish", ("--latest",))):
            self.do(step, *more)

    def test_an_inspection_with_the_former_scripts_does_not_count(self):
        self.up_to("inspect")
        self.do("tooling", "--commit", self.later(), *AGREED)
        self.refuses("publish", "--latest", says="'inspected' was not done")
        self.do("inspect")
        self.do("publish", "--latest")

    def main_moves(self, message="somebody else's"):
        """Another commit is the tip of main, and this clone is where it was."""
        write_text(self.w.clone + "/theirs", message)
        self.w.hub.main = self.w.another(message)
        git("reset", "-q", "--hard", self.w.commit, cwd=self.w.clone)
        return self.w.hub.main

    def test_main_may_move_at_any_time_after_the_publication(self):
        self.up_to("publish")
        self.main_moves("one")
        self.do("check")
        self.do("verify")
        self.assertEqual(self.w.held("run")["started on"], {"ref": TAG, "sha": self.w.commit})
        self.main_moves("two")
        self.w.finish_verify("pending")
        self.do("wait", says="is good")
        self.main_moves("three")
        self.do("verdict", code=publish.INCOMPLETE, says="started on %s at %s and ran the scripts of %s" % (TAG, self.w.commit, self.w.commit))
        self.do("verify")
        self.lost_runner()
        self.main_moves("four")
        self.w.hub.lose = ("answer", "/rerun$")
        self.do("rerun", code=1, says="no answer")
        self.main_moves("five")
        self.do("settle", says="was done; it is closed")
        self.w.finish_verify("passed")
        self.do("wait")
        self.do("verdict", says="VERDICT: PASSED")
        self.assertEqual([p for m, p, _t in self.w.hub.log if "releases/latest" in p][1:], [], "asked for the latest release after the publication")

    def test_a_lost_start_of_a_verification_is_settled_wherever_main_is(self):
        self.up_to("publish")
        self.w.hub.lose = ("answer", "/dispatches$")
        self.do("verify", code=1, says="no answer")
        self.main_moves()
        self.do("settle", says="was done; it is closed")
        self.assertEqual(self.w.held("run")["started on"], {"ref": TAG, "sha": self.w.commit})
        self.w.finish_verify("passed")
        self.do("wait")
        self.do("verdict", says="VERDICT: PASSED")

    def test_main_still_counts_up_to_the_publication_and_right_after_it(self):
        self.up_to("inspect")
        self.w.hub.fault = {("PATCH", "releases/101"): lambda _h, _n: setattr(self.w.hub, "main", "b" * 40)}
        self.do("publish", "--latest", code=1, says="main is at " + "b" * 40)
        self.assertEqual((self.w.held("open"), self.w.held("published")), (None, "2026-12-23T12:00:00Z"))

    def test_other_scripts_verify_from_the_tag_while_main_is_at_a_third_commit(self):
        self.up_to("verify")
        self.w.finish_verify("passed")
        self.do("wait")
        kept = sha256_file(os.path.join(self.w.record, self.w.held("kept"), "bundle", "SHA256SUMS"))
        former, new = self.w.held("run"), self.later()
        self.do("tooling", "--commit", new, *AGREED)
        self.assertEqual((self.w.held("run"), self.w.held("runs before")[-1], self.w.held("tooling before")), (None, former, [self.w.commit]))
        self.assertIsNone(self.w.held("other than tagged"))
        write_text(self.w.clone + "/more", "x")
        self.w.hub.main = self.w.another("a third")
        git("reset", "-q", "--hard", new, cwd=self.w.clone)
        self.refuses("verdict", says="'run' was not done")
        self.do("verify")
        run = self.w.held("run")
        self.assertEqual(run["inputs"]["expected_manifest_sha256"], kept)
        self.assertEqual((run["started on"], run["inputs"]["expected_tooling_sha"], run["inputs"]["expected_source_sha"]), ({"ref": TAG, "sha": self.w.commit}, new, self.w.commit))
        self.w.finish_verify("passed")
        self.do("wait")
        self.do("verdict", says="ran the scripts of " + new)
        self.assertEqual((self.w.held("verifications")[-1]["tooling"], self.w.held("verifications")[-1]["started on"]), (new, {"ref": TAG, "sha": self.w.commit}))

    def test_after_the_publication_other_scripts_have_to_be_on_main_and_to_follow_from_the_release(self):
        self.up_to("publish")
        new = self.later()
        self.w.hub.main = self.w.commit
        self.refuses("tooling", "--commit", new, *AGREED, says=new + " is not on main")
        self.w.hub.main = new
        self.refuses("tooling", "--commit", new, says="who agreed")
        git("checkout", "-q", "--orphan", "other", cwd=self.w.clone)
        self.w.hub.main = self.w.another("other")
        self.refuses("tooling", "--commit", self.w.hub.main, *AGREED, says="does not follow from")
        self.assertEqual(self.w.held("tooling"), self.w.commit)

    def test_scripts_corrected_before_the_publication_verify_the_release(self):
        self.up_to("draft")
        new = self.later()
        self.do("tooling", "--commit", new, *AGREED)
        self.do("build")
        self.assertEqual(self.w.held("run")["started on"], {"ref": "main", "sha": new})
        self.w.finish_build()
        for step, more in (("wait", ()), ("keep", ()), ("inspect", ()), ("publish", ("--latest",)), ("verify", ())):
            self.do(step, *more)
        self.assertEqual(self.w.held("run")["started on"], {"ref": TAG, "sha": self.w.commit})
        self.w.finish_verify("passed")
        self.do("wait")
        self.do("verdict", says="ran the scripts of " + new)

    def test_a_correction_of_what_runs_from_the_tag_waits_for_the_owner_before_the_publication(self):
        self.up_to("inspect")
        for path in publish.TAGGED[1:3]:
            write_text(os.path.join(self.w.clone, path), "corrected")
        self.do("tooling", "--commit", self.later(), *AGREED, says="A verification runs these files from the tag, where they are not corrected: " + ", ".join(publish.TAGGED[1:3]))
        self.do("inspect")
        self.refuses("publish", "--latest", says="The owner decides whether to publish: tagged --decision")
        for said in ((), ("--decision", publish.PLACEHOLDER)):
            self.refuses("tagged", *said, says="who decided it")
        self.do("tagged", "--decision", "the owner, today", says="run from the tag as they are")
        self.do("publish", "--latest")
        self.assertEqual((self.w.held("other than tagged"), self.w.held("tagged decision")), (list(publish.TAGGED[1:3]), "the owner, today"))

    def test_that_decision_is_about_one_correction_only(self):
        self.up_to("draft")
        self.refuses("tagged", "--decision", "the owner", says="change nothing that is run from the tag")
        write_text(os.path.join(self.w.clone, publish.TAGGED[2]), "corrected")
        self.do("tooling", "--commit", self.later(), *AGREED)
        self.do("tagged", "--decision", "the owner, today")
        write_text(self.w.clone + "/script", "corrected again")
        self.w.hub.main = self.w.another("again")
        self.do("tooling", "--commit", self.w.hub.main, *AGREED)
        self.assertIsNone(self.w.held("tagged decision"))
        # The second correction did not touch that file, and the tag still has it as it was.
        self.assertEqual(self.w.held("other than tagged"), [publish.TAGGED[2]])
        self.do("build")
        self.w.finish_build()
        for step in ("wait", "keep", "inspect"):
            self.do(step)
        self.refuses("publish", "--latest", says="tagged --decision")

    def test_a_verification_that_failed_gives_no_verdict_and_a_new_one_is_a_new_run(self):
        self.up_to("verify")
        self.w.finish_verify("passed")
        self.w.runs[-1]["conclusion"] = "failure"
        self.w.jobs["verify (linux-x64)"] = "failure"
        self.do("wait", code=1, says="verify (linux-x64) is failure")
        self.refuses("verdict", says="is no good one")
        self.assertIsNone(self.w.held("verifications"))
        self.do("verify")
        self.assertEqual(len(self.w.runs), 3)

    def test_a_verification_that_lost_a_runner_is_run_again_and_nothing_else_is(self):
        self.up_to("verify")
        self.lost_runner()
        kept = self.w.held("kept")
        for step, more in (("tag", ()), ("draft", ()), ("build", ()), ("keep", ()), ("inspect", ()), ("publish", ("--latest",)), ("verdict", ())):
            self.refuses(step, *more)
        before = self.w.hub.writes()
        self.do("rerun")
        self.refuses("verdict", says="is no good one")
        self.w.finish_verify("pending")
        self.do("wait", says="attempt 2, is good")
        self.do("verdict", code=publish.INCOMPLETE, says="VERDICT: INCOMPLETE")
        run = self.w.held("run")
        self.assertEqual(self.w.hub.writes(), before + [("POST", "actions/runs/%d/rerun" % run["id"])])
        self.assertEqual((run["mode"], run["attempt"], len(self.w.runs), self.w.held("kept")), ("verify-published", 2, 2, kept))
        self.assertEqual([(v["run"], v["attempt"], v["verdict"]) for v in self.w.held("verifications")], [(run["id"], 2, "incomplete")])
        self.refuses("rerun", says="only a run that failed")

    def test_a_lost_answer_to_that_is_settled_first(self):
        self.up_to("verify")
        self.lost_runner()
        self.w.hub.lose = ("answer", "/rerun$")
        self.do("rerun", code=1, says="no answer")
        for step in ("rerun", "verify", "wait", "verdict"):
            self.refuses(step, says="is open")
        self.do("settle", says="was done; it is closed")
        self.w.finish_verify("passed")
        self.do("wait")
        self.do("verdict", says="PASSED")
        self.assertEqual(len([w for w in self.w.hub.writes() if w[1].endswith("/rerun")]), 1)

    def asked_for_the_latest(self):
        return len([p for _m, p, _t in self.w.hub.log if "releases/latest" in p])

    def test_main_moves_during_the_publication_and_another_release_is_the_latest(self):
        """The first finding does not hide the second, and what was found stays in sight without stopping anything."""
        self.up_to("inspect")
        self.w.hub.release("v0.9.0", draft=False)
        self.w.hub.fault = {("PATCH", "releases/101"): lambda _h, _n: setattr(self.w.hub, "main", "b" * 40)}
        said = self.do("publish", "--latest", code=1, says="is public since 2026-12-23T12:00:00Z, but")
        self.w.hub.fault = {}
        for words in ("main is at " + "b" * 40, "the latest release is v0.9.0"):
            self.assertIn(words, said)
            self.assertIn(words, json.dumps(self.w.held("after the publication")))
        self.assertEqual((self.w.held("published"), self.w.held("open")), ("2026-12-23T12:00:00Z", None))
        self.refuses("publish", "--latest", says="the release is public")
        asked = self.asked_for_the_latest()
        self.do("check")
        self.do("verify")
        self.w.finish_verify("passed")
        self.do("wait")
        verdict = self.do("verdict", says="VERDICT: PASSED")
        self.assertEqual(self.asked_for_the_latest(), asked)
        for said in (verdict, self.do("verdict"), self.do("status")):
            self.assertIn("AFTER THE PUBLICATION, nothing else changed: main is at " + "b" * 40, said)
            self.assertIn("AFTER THE PUBLICATION, the latest release: the latest release is v0.9.0", said)
        self.assertEqual(self.w.hub.writes().count(("PATCH", "releases/101")), 1)

    def test_what_was_not_good_can_be_looked_at_again_and_only_that(self):
        self.up_to("inspect")
        old = self.w.hub.release("v0.9.0", draft=False)
        self.do("publish", "--latest", code=1, says="but the latest release is v0.9.0")
        self.main_moves()  # it may, by now, and it was good right after the publication
        self.do("settle", code=1, says="the latest release is v0.9.0")
        self.w.hub.releases.remove(old)
        self.assertNotIn("main is at", self.do("settle", says="the latest release is " + TAG))
        self.assertNotIn("AFTER THE PUBLICATION", self.do("status"))
        self.refuses("settle", says="no write is open")

    def test_a_comparison_that_nobody_finished_is_not_a_good_one(self):
        """GitHub gives no answer, or the command ends right after the publication was recorded."""
        def ends(*_a):
            raise KeyboardInterrupt
        for name in ("no answer", "ended"):
            with self.subTest(name):
                self.setUp()
                self.up_to("inspect")
                if name == "ended":
                    with mock.patch.object(publish, "after_publication", ends), self.assertRaises(KeyboardInterrupt):
                        self.do("publish", "--latest")
                else:
                    self.w.hub.fault = {("GET", "releases/latest"): lambda h, _n: h.answer(500, {}) or True}
                    self.do("publish", "--latest", code=1, says="but")
                    self.w.hub.fault = {}
                self.assertEqual((self.w.held("published"), self.w.held("open")), ("2026-12-23T12:00:00Z", None))
                self.do("status", says="AFTER THE PUBLICATION, the latest release: ")
                self.do("settle", says="the latest release is " + TAG)
                self.assertNotIn("AFTER THE PUBLICATION", self.do("status"))

    def test_a_publication_that_is_settled_is_compared_in_the_same_way(self):
        self.up_to("inspect")
        self.w.hub.release("v0.9.0", draft=False)
        self.w.hub.lose = ("answer", "/releases/101$")
        self.do("publish", "--latest", code=1, says="no answer")
        self.assertIsNone(self.w.held("after the publication"))
        self.w.hub.main = "b" * 40
        said = self.do("settle", code=1, says="is public since")
        self.assertIn("main is at " + "b" * 40, said)
        self.assertIn("the latest release is v0.9.0", said)
        self.assertIsNone(self.w.held("open"))

    def test_a_good_publication_leaves_nothing_to_say(self):
        self.up_to("publish")
        self.assertEqual(set(self.w.held("after the publication").values()), {publish.GOOD})
        self.assertNotIn("AFTER THE PUBLICATION", self.do("status"))

    def test_a_newer_release_supersedes_this_one_before_its_deferred_check(self):
        self.up_to("verified")
        self.do("verdict", code=publish.INCOMPLETE)
        self.w.hub.release("v1.1.0", draft=False)  # now the latest
        self.do("verify")
        self.w.finish_verify(published.SUPERSEDED)
        self.do("wait")
        said = self.do("verdict", code=publish.SUPERSEDED, says="VERDICT: SUPERSEDED")
        self.assertEqual(said.count("passed"), 2 * len(publish.TARGETS))
        self.assertEqual([v["verdict"] for v in self.w.held("verifications")], ["incomplete", "superseded"])
        self.assertNotIn(publish.SUPERSEDED, (0, 1, 2, publish.INCOMPLETE))

    def test_platforms_that_end_differently(self):
        self.up_to("publish")
        for states, code, says in (({"linux-arm64": "passed", "linux-x64": published.SUPERSEDED, "macos-arm64": "passed"}, publish.SUPERSEDED, "SUPERSEDED"), ({"linux-arm64": "pending", "linux-x64": published.SUPERSEDED, "macos-arm64": "passed"}, publish.INCOMPLETE, "INCOMPLETE")):
            with self.subTest(says):
                self.do("verify")
                self.w.finish_verify(states)
                self.do("wait")
                self.do("verdict", code=code, says="VERDICT: " + says)
        self.assertEqual(self.w.held("verifications")[-1]["platforms"], {"linux-arm64": "incomplete", "linux-x64": "superseded", "macos-arm64": "passed"})

    def test_scripts_that_do_not_follow_from_the_source(self):
        self.up_to("draft")
        git("checkout", "-q", "--orphan", "other", cwd=self.w.clone)
        self.w.hub.main = self.w.another("other")
        self.refuses("tooling", "--commit", self.w.hub.main, *AGREED, says="does not follow from")
        self.assertEqual(self.w.held("tooling"), self.w.commit)


if __name__ == "__main__":
    unittest.main()
