"""The way from an accepted commit to a verdict, and what a step refuses."""

import contextlib
import io
import json
import os
import re
import shlex
import unittest
from unittest import mock

import github
import publish
import published
from common import read_text, write_text
from fake_github import FakeGitHub
from publisher import ALL, BY, Case, DISPATCH, GH, REPO, TAG, WRITES, git

PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../../docs/releasing.md")


class TheWay(Case):
    def test_from_the_commit_to_a_verdict(self):
        self.up_to("verified", short=False)
        self.assertIn("Verify again after 2026-12-24T12:00:00Z", self.do("verdict", code=publish.INCOMPLETE, says="VERDICT: INCOMPLETE"))
        self.do("verify")
        self.w.finish_verify("passed")
        self.do("wait")
        self.do("verdict", says="VERDICT: PASSED")
        self.assertEqual(self.w.hub.writes(), [w[1] for w in ALL] + [DISPATCH])
        self.assertEqual([v["verdict"] for v in self.w.held("verifications")], ["incomplete", "passed"])
        self.assertEqual([(h["what"], h["result"], h["authorization"]) for h in self.w.held("history")], [(w[0], "done", BY[1]) for w in ALL] + [("run", "done", BY[1])])

    def test_the_tag_is_the_annotated_one_of_the_configured_person(self):
        self.up_to("tag")
        sha = self.w.hub.refs[TAG]["sha"]
        self.assertEqual((self.w.hub.refs[TAG]["type"], self.w.hub.tags[sha]), ("tag", {"type": "commit", "sha": self.w.commit}))
        self.assertEqual([self.w.hub.said[sha]["tagger"][k] for k in ("name", "email")], ["Tag Ger", "tagger@invalid"])
        self.assertEqual(git("tag", cwd=self.w.clone), "")

    def test_nobody_is_made_up_as_the_tagger(self):
        self.begin()
        for key in ("user.name", "user.email"):
            old = git("config", key, cwd=self.w.clone)
            git("config", "--unset", key, cwd=self.w.clone)
            self.refuses("tag", says="git has no usable " + key)
            git("config", key, old, cwd=self.w.clone)
        self.assertIsNone(self.w.held("open"))
        self.do("tag")

    def test_a_write_needs_its_authorization(self):
        self.begin()
        for text in ("", " ", publish.PLACEHOLDER):
            self.refuses("tag", "--authorization", text, says="needs --authorization")
        self.assertIsNone(self.w.held("open"))

    def test_no_test_gets_the_login(self):
        self.begin()
        self.assertEqual(len(self.tested), 2)
        for env in self.tested:
            self.assertFalse([k for k in env if "TOKEN" in k or "SECRET" in k])
        self.assertNotIn("made-up", read_text(os.path.join(self.w.record, "release.json")))

    def test_each_step_needs_the_one_before(self):
        self.begin()
        for step, more in (("draft", ()), ("build", ()), ("rerun", ()), ("wait", ()), ("keep", ()), ("inspect", ()), ("publish", ("--latest",)), ("verify", ()), ("verdict", ()), ("settle", ()), ("abandon", ("--decision", "x"))):
            with self.subTest(step):
                self.refuses(step, *more)

    def test_no_step_is_done_twice(self):
        self.up_to("publish")
        for step, more in (("tag", ()), ("draft", ()), ("build", ()), ("rerun", ()), ("keep", ()), ("inspect", ()), ("publish", ("--latest",))):
            with self.subTest(step):
                self.refuses(step, *more)
        self.begin(code=1, says="a record is begun once")


class Procedure(unittest.TestCase):
    """docs/releasing.md and publish.py say the same."""

    @unittest.skipUnless(os.path.exists(PAGE), "the scripts are here without the documents")
    def test_every_command_is_one_and_every_step_is_described(self):
        page, used = read_text(PAGE), set()
        blocks = "".join(re.findall(r"^ *```bash\n(.*?)^ *```$", page, re.M | re.S)).replace("\\\n", " ")
        for line in re.findall(r"python3 \.github/scripts/release/publish\.py ([^\n]*)", blocks):
            a = publish.parser().parse_args([w for w in shlex.split(line) if w != "&&"])
            used.add(a.step)
            with self.subTest(line):
                self.assertEqual((a.authorization, a.decision), (publish.PLACEHOLDER if a.step in WRITES else None, publish.PLACEHOLDER if a.step == "abandon" else None))
                self.assertTrue(a.record or a.step == "status" and a.repo == publish.documented.REPOSITORY)
        self.assertEqual(used, {"begin", "tag", "draft", "build", "wait", "keep", "inspect", "publish", "verify", "rerun", "verdict", "status", "settle", "abandon"})
        for step in ["begin", "status"] + list(publish.STEPS):
            self.assertRegex(page, r"publish\.py %s |`%s[ `]" % (step, step))
        for option in re.findall(r"`(?:\w+ )?(--[a-z-]+)[ `]", page):
            self.assertIn(option, publish.parser().format_help())


class Receiver(Case):
    def test_no_setting_of_git_or_gh_leads_a_write_elsewhere(self):
        other = os.path.join(self.w.dir, "other.git")
        git("clone", "-q", "--bare", self.w.clone, other)
        git("config", "remote.origin.pushurl", other, cwd=self.w.clone)
        git("config", "url.%s.insteadOf" % other, "https://github.com/", cwd=self.w.clone)
        with mock.patch.dict(os.environ, {"GH_HOST": "elsewhere.invalid", "GH_REPO": "elsewhere.invalid/o/r"}):
            self.up_to("verify", short=False)
        self.assertEqual([git("tag", cwd=d) for d in (other, self.w.elsewhere)], ["", ""])
        self.assertEqual(self.w.hub.writes(), [w[1] for w in ALL])

    def test_the_address_and_the_login_are_those_of_github(self):
        asked = []
        with mock.patch.dict(os.environ, {"GH_HOST": "elsewhere.invalid", "GH_REPO": "o/other", "GH_ENTERPRISE_TOKEN": "x"}), mock.patch.object(publish, "gh", GH), \
                mock.patch.object(publish, "run", lambda argv, env: asked.append((argv, env)) or "made-up\n"), \
                mock.patch.object(github.GitHub, "request", lambda hub, method, url, **_how: asked.append((method, url, hub.token)) or (404, {}, b"")), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(publish.main(["status", "--repo", REPO, "--tag", TAG]), 1)
        (argv, env), said = asked
        self.assertEqual((argv, said), (["gh", "auth", "token", "--hostname", "github.com"], ("GET", "https://api.github.com/repos/" + REPO, "made-up")))
        self.assertFalse({"GH_HOST", "GH_REPO", "GH_ENTERPRISE_TOKEN"} & set(env))

    def test_a_write_follows_no_redirect(self):
        other = FakeGitHub(REPO)
        self.addCleanup(other.close)
        self.begin()
        for status in (301, 302, 307, 308):
            with self.subTest(status):
                self.w.hub.fault = {("POST", "git/tags"): lambda h, _n: h.answer(status, b"", [("Location", other.url + h.path)]) or True}
                self.do("tag", code=1, says="with %d; use `settle`" % status)
                self.assertEqual((other.log, self.w.held("open")["what"], self.w.hub.refs), ([], "tag object", {}))
                self.do("abandon", "--decision", "a test")


class Tooling(Case):
    def later(self):
        write_text(self.w.clone + "/script", "corrected")
        self.w.hub.main = self.w.another("scripts")
        return self.w.hub.main

    def test_corrected_scripts_build_the_same_source(self):
        self.up_to("build")
        self.refuses("tooling", "--commit", "b" * 40, says="is not finished")
        self.w.finish_build("failure")
        self.do("wait", code=1)
        self.refuses("tooling", "--commit", self.w.commit, says="nothing to change")
        new = self.later()
        self.refuses("build")
        self.refuses("tooling", "--commit", "b" * 40)
        self.assertEqual(self.w.held("tooling"), self.w.commit)
        self.do("tooling", "--commit", new)
        self.do("build")
        self.assertEqual([self.w.held("run")["inputs"][k] for k in ("expected_source_sha", "expected_tooling_sha")], [self.w.commit, new])
        self.w.finish_build()
        for step, more in (("wait", ()), ("keep", ()), ("inspect", ()), ("publish", ("--latest",))):
            self.do(step, *more)

    def test_an_inspection_with_the_former_scripts_does_not_count(self):
        self.up_to("inspect")
        self.do("tooling", "--commit", self.later())
        self.refuses("publish", "--latest", says="'inspected' was not done")
        self.do("inspect")
        self.do("publish", "--latest")

    def test_corrected_scripts_verify_a_public_release(self):
        self.up_to("verify")
        self.w.finish_verify("passed")
        self.do("wait")
        self.do("tooling", "--commit", self.later())
        self.do("verify")
        self.w.finish_verify("passed")
        self.do("wait")
        self.do("verdict", says="PASSED")

    def main_moves(self):
        """Somebody else's commit is the tip of main, and this clone is where it was."""
        new = self.later()
        git("reset", "-q", "--hard", self.w.commit, cwd=self.w.clone)
        return new

    def with_the_scripts_of(self, new):
        """What the procedure says after the review: a clone at the new commit, the record told, and step 7 as a new run."""
        git("reset", "-q", "--hard", new, cwd=self.w.clone)
        self.refuses("verify", says="the checkout is at")
        self.do("tooling", "--commit", new)
        self.refuses("verdict", says="'run' was not done")
        self.do("verify")
        self.w.finish_verify("passed")
        self.do("wait")
        self.do("verdict", says="PASSED")
        self.assertEqual([(v["run"], v["verdict"]) for v in self.w.held("verifications")], [(self.w.runs[-1]["id"], "passed")])

    def test_main_that_moves_between_the_publication_and_the_verification(self):
        self.up_to("publish")
        new = self.main_moves()
        self.refuses("verify", says="main is at " + new)
        self.assertEqual((self.w.held("open"), len(self.w.runs)), (None, 1))
        self.with_the_scripts_of(new)

    def test_main_that_moves_between_a_good_run_and_its_verdict(self):
        self.up_to("verify")
        self.w.finish_verify("passed")
        self.do("wait")
        run, new = self.w.held("run"), self.main_moves()
        for step in ("verdict", "verify", "rerun"):
            self.refuses(step)
        self.refuses("verdict", says="main is at " + new)
        self.assertEqual((self.w.held("run"), self.w.held("verifications")), (run, None))
        self.with_the_scripts_of(new)
        self.assertIn(run["id"], [r["id"] for r in self.w.held("runs before")])

    def test_main_that_moves_while_the_verification_runs(self):
        self.up_to("verify")
        new = self.main_moves()
        git("reset", "-q", "--hard", new, cwd=self.w.clone)
        self.refuses("tooling", "--commit", new, says="is not finished")
        git("reset", "-q", "--hard", self.w.commit, cwd=self.w.clone)
        self.w.finish_verify("passed")
        self.do("wait", says="is good")
        self.refuses("verdict", says="main is at " + new)
        self.with_the_scripts_of(new)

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

    def lost_runner(self):
        self.w.finish_verify("passed")
        self.w.runs[-1]["conclusion"] = "failure"
        self.w.jobs["verify (linux-x64)"] = "failure"
        self.do("wait", code=1, says="verify (linux-x64) is failure")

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

    def test_a_latest_release_that_is_not_confirmed_is_looked_at_again_and_not_published_again(self):
        self.up_to("inspect")
        other = self.w.hub.release("v0.9.0", draft=False)
        self.do("publish", "--latest", code=1, says="is public since 2026-12-23T12:00:00Z, but the latest release is v0.9.0")
        self.assertEqual((self.w.held("published"), self.w.held("open")), ("2026-12-23T12:00:00Z", None))
        self.refuses("publish", "--latest", says="the release is public")
        self.do("verify")
        self.w.finish_verify("passed")
        self.do("wait")
        self.refuses("verdict", says="the latest release is v0.9.0")
        self.w.hub.releases.remove(other)
        self.w.hub.releases.insert(0, other)
        self.do("verdict", says="VERDICT: PASSED")
        self.assertEqual(self.w.hub.writes().count(("PATCH", "releases/101")), 1)

    def test_scripts_that_do_not_follow_from_the_source(self):
        self.up_to("draft")
        git("checkout", "-q", "--orphan", "other", cwd=self.w.clone)
        self.w.hub.main = self.w.another("other")
        self.refuses("tooling", "--commit", self.w.hub.main, says="does not follow from")
        self.assertEqual(self.w.held("tooling"), self.w.commit)


class Refusals(Case):
    def test_begin(self):
        self.begin(commit="b" * 40, code=1)
        self.begin(commit=self.w.commit[:12], code=1)
        self.approve(source_sha="b" * 40)
        self.begin(code=1, says="the approved programs are those of")
        self.approve()
        self.w.hub.push = False
        self.begin(code=1, says="may not write")
        self.w.hub.push = True
        write_text(self.w.clone + "/more", "x")
        self.begin(code=1, says="not clean")
        os.remove(self.w.clone + "/more")
        self.w.hub.tag(TAG, self.w.commit)
        self.begin(code=1, says="not from this record")
        self.w.hub.refs.clear()
        self.w.hub.release(TAG)
        self.begin(code=1, says="not from this record")
        self.w.hub.releases.clear()
        self.do("begin", "--repo", REPO, "--tag", TAG, "--commit", self.w.commit, "--approved", self.approved, "--pr", "2", code=1, says="a rehearsal says --rehearsal")
        self.do("begin", "--repo", publish.documented.REPOSITORY, "--tag", TAG, "--commit", self.w.commit, "--approved", self.approved, "--rehearsal", code=1, says="the real repository")
        self.assertFalse(os.path.exists(self.w.record))
        self.assertEqual([n for n in os.listdir(self.w.dir) if n.startswith(".record")], [])
        self.begin()

    def test_the_real_repository_needs_its_merged_pull_request(self):
        with mock.patch.object(publish.documented, "REPOSITORY", REPO):
            start = lambda **how: self.do("begin", "--repo", REPO, "--tag", TAG, "--commit", self.w.commit, "--approved", self.approved, "--pr", "2", **how)
            good = self.w.pull
            for change in (dict(merged=False), dict(base={"ref": "feature"}), dict(head={"sha": "b" * 40})):
                with self.subTest(change):
                    self.w.pull = dict(good, **change)
                    start(code=1, says="is not the merged one")
            self.w.pull = good
            start()

    def test_a_program_that_was_not_tested(self):
        held = json.loads(read_text(self.approved))
        held["programs"]["linux-x64"]["libexec/nokori-meter/nokori"] = ["0" * 64]
        write_text(self.approved, json.dumps(held))
        self.up_to("keep")
        self.refuses("inspect", says="UNKNOWN  linux-x64")
        self.refuses("publish", "--latest")
        self.assertTrue(self.w.hub.releases[0]["draft"])

    def test_a_run_that_failed(self):
        self.up_to("build")
        self.w.finish_build("failure")
        self.do("wait", code=1, says="build (linux-x64) is failure")
        self.refuses("keep")
        self.do("rerun")
        self.w.finish_build()
        self.do("wait", says="attempt 2, is good")
        self.do("keep")
        self.assertTrue(self.w.held("kept").endswith("-2"))

    def test_a_run_that_somebody_else_ran_again(self):
        self.up_to("failed")
        self.w.runs[0].update(run_attempt=2, status="queued", conclusion=None)
        self.refuses("rerun", says="is at attempt 2")

    def test_a_draft_with_part_of_the_files_is_not_filled_up(self):
        self.up_to("failed")
        self.w.hub.asset(self.w.hub.releases[0], "SHA256SUMS", b"x")
        for step in ("rerun", "build"):
            self.refuses(step, says="holds SHA256SUMS")

    def test_a_green_run_whose_jobs_are_not_all_there(self):
        self.up_to("build")
        self.w.finish_build()
        good = dict(self.w.jobs)
        for change in (lambda j: j.pop("build (linux-x64)"), lambda j: j.update(attach="skipped"), lambda j: j.update(verify="success"), lambda j: j.update(more="success"), lambda j: j.clear()):
            self.w.jobs = dict(good)
            change(self.w.jobs)
            self.do("wait", code=1, says="ended with success: ")
            self.refuses("keep")
        self.w.jobs = good
        self.do("wait")
        self.do("keep")

    def test_files_of_another_run_are_not_kept_and_leave_nothing(self):
        self.up_to("wait")
        path = os.path.join(self.w.artifacts[("900", "collection-1")], "collection.json")
        held = json.loads(read_text(path))
        for change in (dict(run=dict(held["run"], attempt=2)), dict(run=dict(held["run"], run=1)), dict(run=dict(held["run"], repository="o/other")), dict(manifest_sha256="0" * 64), dict(state="candidate"), dict(tooling_sha="b" * 40)):
            with self.subTest(change):
                write_text(path, json.dumps(dict(held, **change)))
                self.refuses("keep", says="not that of this run")
                self.assertIsNone(self.w.held("kept"))
        missing = self.w.artifacts.pop(("900", "evidence-linux-x64-1"))
        write_text(path, json.dumps(held))
        self.refuses("keep", says="no artifact matches")
        self.assertFalse([n for n in os.listdir(self.w.record) if n.startswith("build-") and not n.endswith(".part")])
        self.w.artifacts[("900", "evidence-linux-x64-1")] = missing
        self.do("keep")

    def test_the_latest_release_is_what_was_asked_for(self):
        self.up_to("inspect")
        self.refuses("publish", says="--latest")
        self.refuses("publish", "--latest", "--not-latest")
        self.w.hub.release("v2.0.0", draft=False)
        self.do("publish", "--latest", code=1, says="the latest release is v2.0.0")
        self.assertEqual((self.w.held("published"), self.w.held("open")), ("2026-12-23T12:00:00Z", None))

    def test_a_correction_of_an_older_version_is_not_the_latest(self):
        self.up_to("inspect")
        self.do("publish", "--not-latest", says="the latest release is None")
        self.assertFalse(self.w.hub.releases[0]["latest"])

    def test_the_age_limit_is_waived_in_a_rehearsal_only(self):
        self.up_to("publish")
        record = os.path.join(self.w.record, "release.json")
        held = json.loads(read_text(record))
        with mock.patch.object(publish.documented, "REPOSITORY", REPO):
            write_text(record, json.dumps(dict(held, rehearsal=False, pr=2)))
            self.refuses("verify", "--waive-age", says="in a rehearsal only")
        write_text(record, json.dumps(held))
        self.do("verify", "--waive-age")
        self.assertEqual(self.w.held("run")["inputs"]["waive_age"], "true")

    def test_results_of_something_else_give_no_verdict(self):
        changes = {"another manifest": lambda t, f: f.update(manifest_sha256="0" * 64), "another target": lambda t, f: f.update(target="linux-x64"), "another time": lambda t, f: f.update(published_at="2026-12-22T00:00:00Z"),
                   "a verdict that its routes do not give": lambda t, f: f.update(verdict="passed"), "a route that failed": lambda t, f: f["routes"]["by hand"].update(state="failed"),
                   "a waiver that calls itself passed": lambda t, f: (f["routes"]["mise, no version"].update(state="passed"), f.update(verdict="passed", settings=published.WAIVED + " for one command"))}
        self.up_to("publish")
        for name, change in changes.items():
            with self.subTest(name):
                self.do("verify")
                self.w.finish_verify("pending", change)
                self.do("wait")
                self.refuses("verdict")
                self.assertIsNone(self.w.held("verifications"))

    def test_public_files_that_are_others_from_here(self):
        self.up_to("verify")
        self.w.finish_verify("passed")
        self.do("wait")
        with mock.patch.object(publish, "anonymous", lambda _url: b"other"):
            self.refuses("verdict", says="downloads from here as another file")

    def test_status_reads_and_judges_nothing_with_and_without_a_record(self):
        self.up_to("build")
        before, held = self.w.hub.writes(), read_text(os.path.join(self.w.record, "release.json"))
        said = self.do("status")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(publish.main(["status", "--repo", REPO, "--tag", TAG], hub_for=lambda repo: github.GitHub(repo, "made-up", self.w.hub.url, self.w.hub.url)), 0)
        for part in ("tag: {", "release 101: draft", "no file", "run 900 attempt 1", "main: " + self.w.commit):
            self.assertIn(part, said)
            self.assertIn(part, out.getvalue())
        self.assertEqual((self.w.hub.writes(), read_text(os.path.join(self.w.record, "release.json"))), (before, held))


if __name__ == "__main__":
    unittest.main()
