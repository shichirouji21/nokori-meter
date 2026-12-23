"""The whole way from an accepted commit to a verdict, against a real git remote, GitHub's API over HTTP, and a `gh`
that does what each command does. Every write also with its answer lost."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest import mock

import collect
import github
import identities
import package
import publish
import published
import test_collect
from common import TARGETS, Refused, write_text
from fake_github import FakeGitHub

REPO, TAG = "o/rehearsal", "v1.0.0"
GIT = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@invalid", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@invalid"}


def git(*argv, cwd=None):
    return subprocess.run(["git", *argv], cwd=cwd, env=dict(os.environ, **GIT), check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.decode().strip()


class World:
    """A repository, its remote, GitHub and gh."""

    def __init__(self, directory):
        self.dir = directory
        self.clone, self.remote, self.record = (os.path.join(directory, n) for n in ("clone", "remote.git", "record"))
        os.mkdir(self.clone)
        git("init", "-q", "-b", "main", cwd=self.clone)
        write_text(self.clone + "/CHANGELOG.md", "# Changelog\n\n## Unreleased\n\n## 1.0.0\n\nFirst.\n")
        git("add", ".", cwd=self.clone)
        git("commit", "-q", "-m", "one", cwd=self.clone)
        self.commit = git("rev-parse", "HEAD", cwd=self.clone)
        git("clone", "-q", "--bare", self.clone, self.remote)
        git("remote", "add", "origin", self.remote, cwd=self.clone)
        self.hub = FakeGitHub(REPO)
        self.hub.before = self.sync
        self.hub.fault = {("GET", "."): self.more}
        self.runs, self.jobs, self.artifacts, self.calls, self.lose = [], {}, {}, [], None
        self.push, self.pull, self.waits = True, {"merged": True, "base": {"ref": "main"}, "head": {"sha": self.commit}}, 0

    def sync(self, _method="", path="/git/"):
        if "/git/" not in path:
            return
        self.hub.refs.clear()
        self.hub.tags.clear()
        for line in git("for-each-ref", "--format=%(refname:strip=2) %(objecttype) %(objectname) %(*objectname)", "refs/tags", cwd=self.remote).splitlines():
            name, kind, sha, *peeled = line.split()
            self.hub.refs[name] = {"type": kind, "sha": sha}
            if peeled:
                self.hub.tags[sha] = {"type": "commit", "sha": peeled[0]}

    def more(self, h, _n):
        path = h.path.split("?")[0]
        base = "/repos/" + REPO
        first = "page=" not in h.path or h.path.endswith("page=1")
        if path == base:
            answer = {"full_name": REPO, "default_branch": "main", "permissions": {"push": self.push}}
        elif path == base + "/git/ref/heads/main":
            answer = {"ref": "refs/heads/main", "object": {"type": "commit", "sha": git("rev-parse", "refs/heads/main", cwd=self.remote)}}
        elif path.startswith(base + "/git/matching-refs/tags/"):
            answer = [{"ref": "refs/tags/" + n, "object": o} for n, o in self.hub.refs.items() if n.startswith(path.rsplit("/", 1)[1])]
        elif "/compare/" in path:
            old, new = path.rsplit("/", 1)[1].split("...")
            follows = subprocess.run(["git", "merge-base", "--is-ancestor", old, new], cwd=self.remote).returncode == 0
            answer = {"status": "ahead" if follows else "diverged", "merge_base_commit": {"sha": old if follows else "0" * 40}}
        elif path.startswith(base + "/pulls/"):
            answer = self.pull
        elif path == base + "/releases/latest":
            public = [r for r in self.hub.releases if not r["draft"] and r.get("latest", True)]
            answer = public[-1] if public else {}
        elif path.endswith("/runs"):
            answer = {"workflow_runs": self.runs[::-1] if first else []}
        elif path.endswith("/jobs"):
            answer = {"jobs": [{"name": n, "conclusion": c} for n, c in self.jobs.items()] if first else []}
        elif "/actions/runs/" in path:
            answer = next(r for r in self.runs if str(r["id"]) == path.rsplit("/", 1)[1])
        else:
            return False
        h.answer(200, answer)
        return True

    # ---- gh

    def gh(self, *argv):
        self.calls.append(argv)
        what, option = argv[:2], lambda n: argv[argv.index(n) + 1]
        if self.lose == ("before",) + what:
            self.lose = None
            raise Refused("gh: no answer")
        said = getattr(self, "gh_" + "_".join(what))(argv, option)
        if self.lose == what:
            self.lose = None
            raise Refused("gh: no answer")
        return said or ""

    def gh_release_create(self, argv, option):
        self.sync()
        assert "--draft" in argv and "--verify-tag" in argv and argv[2] in self.hub.refs
        with open(option("--notes-file"), encoding="utf-8") as f:
            self.hub.release(argv[2], body=f.read())

    def gh_release_edit(self, argv, option):
        release = next(r for r in self.hub.releases if r["tag_name"] == argv[2])
        release.update(draft=False, published_at="2026-12-23T12:00:00Z", latest="--latest" in argv)

    def gh_workflow_run(self, argv, option):
        given = dict({k: "" for k in ("release_tag", "expected_source_sha", "expected_tooling_sha", "expected_release_id", "expected_manifest_sha256", "request")}, waive_age="false")
        given.update(argv[i + 1].split("=", 1) for i, a in enumerate(argv) if a == "-f")
        self.start(given)
        return "started\nhttps://github.com/%s/actions/runs/%d\n" % (REPO, self.runs[-1]["id"])

    def start(self, given, **more):
        self.runs.append(dict({"id": 900 + len(self.runs), "run_attempt": 1, "path": github.WORKFLOW, "event": "workflow_dispatch", "head_sha": git("rev-parse", "refs/heads/main", cwd=self.remote), "status": "queued",
                               "conclusion": None, "display_title": github.title_of(given), "created_at": publish.now(), "repository": {"full_name": REPO}}, **more))

    def gh_run_rerun(self, argv, option):
        run = next(r for r in self.runs if str(r["id"]) == argv[2])
        run.update(run_attempt=run["run_attempt"] + 1, status="queued", conclusion=None)

    def gh_run_download(self, argv, option):
        held = self.artifacts.get((argv[2], option("-n")))
        if held is None:
            raise Refused("no artifact matches " + option("-n"))
        shutil.copytree(held, option("-D"))

    # ---- what the workflow does

    def finish_build(self, conclusion="success", attach=True):
        run = self.runs[-1]
        run.update(status="completed", conclusion=conclusion)
        self.jobs = dict({n: "success" for n in publish.JOBS["build-and-attach"]}, public="skipped", verify="skipped")
        if conclusion != "success":
            self.jobs.update({"build (linux-x64)": "failure", "collect": "skipped", "attach": "skipped"})
            return
        base = os.path.join(self.dir, "run-%d-%d" % (run["id"], run["run_attempt"]))
        given, bundle = os.path.join(base, "in"), os.path.join(base, "bundle")
        expected = {"tag": TAG, "state": "tagged", "source_sha": self.commit, "tooling_sha": run["head_sha"], "run": {"repository": REPO, "run": run["id"], "attempt": run["run_attempt"], "mode": "build-and-attach"}}
        with mock.patch.multiple(test_collect, SOURCE=self.commit, TOOLING=run["head_sha"], EXPECTED=expected):
            test_collect.make_input(given)
        collect.collect(given, bundle, os.path.join(base, "collection"), expected, test_collect.examine)
        names = {"release-bundle": bundle, "collection": os.path.join(base, "collection")}
        names.update({"evidence-" + t: os.path.join(given, t) for t in TARGETS})
        self.artifacts.update({(str(run["id"]), "%s-%d" % (n, run["run_attempt"])): p for n, p in names.items()})
        for name in sorted(os.listdir(bundle)) if attach else []:
            with open(os.path.join(bundle, name), "rb") as f:
                self.hub.asset(self.hub.releases[-1], name, f.read())

    def finish_verify(self, state="pending", change=lambda _target, _found: None):
        run = self.runs[-1]
        run.update(status="completed", conclusion="success")
        self.jobs = dict({n: "success" for n in publish.JOBS["verify-published"]}, draft="skipped", build="skipped", collect="skipped", attach="skipped")
        for target in TARGETS:
            last = {"state": state, "command": "x"}
            if state != "passed":
                last["until"] = "2026-12-24T12:00:00Z"
            found = {"repository": REPO, "tag": TAG, "commit": self.commit, "manifest_sha256": self.held("manifest"), "target": target, "published_at": self.held("published"), "settings": "none of the client's settings changed",
                     "routes": {"by hand": {"state": "passed"}, "mise, fixed version": {"state": "passed"}, "mise, no version": last}}
            found["verdict"] = published.verdict(found["routes"])
            change(target, found)
            path = os.path.join(self.dir, "public-%d-%d" % (run["id"], run["run_attempt"]), target)
            write_text(path + "/public.json", json.dumps(found))
            self.artifacts[(str(run["id"]), "public-%s-%d" % (target, run["run_attempt"]))] = path

    def held(self, key):
        with open(os.path.join(self.record, "release.json"), encoding="utf-8") as f:
            return json.load(f).get(key)

    def writes(self):
        return [c[:2] for c in self.calls if c[:2] not in (("run", "download"),)]


class Case(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.w = World(os.path.realpath(d.name))
        self.addCleanup(self.w.hub.close)
        self.tested, real = [], publish.run

        def run(argv, **how):
            if any(str(x).endswith(("selftest.py", "preflight.py")) for x in argv):
                self.tested.append(how.get("env"))
                return ""
            return real(argv, **how)
        hub = lambda url: self.w.hub.data[next(a["id"] for r in self.w.hub.releases if not r["draft"] for a in r["assets"] if url.endswith("/%s/%s" % (TAG, a["name"])))]
        for patch in (mock.patch.object(publish, "CHECKOUT", self.w.clone), mock.patch.object(publish, "gh", self.w.gh), mock.patch.object(publish, "run", run), mock.patch.object(publish, "anonymous", hub),
                      mock.patch.dict(os.environ, dict(GIT, GH_TOKEN="made-up", MY_SECRET="x")), mock.patch.object(time, "sleep", lambda _s: setattr(self.w, "waits", self.w.waits + 1))):
            patch.start()
            self.addCleanup(patch.stop)
        self.approved = os.path.join(self.w.dir, "approved.json")
        self.approve()

    def approve(self, **more):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.multiple(test_collect, SOURCE=self.w.commit, TOOLING=self.w.commit):
                test_collect.make_input(d + "/in")
            programs = {t: collect.inner_programs(os.path.join(d, "in", t, package.asset_name(TAG, t)))[0] for t in TARGETS}
        held = {"tag": TAG, "source_sha": self.w.commit, "run": {"run": 1}, "programs": programs}
        write_text(self.approved, json.dumps(dict(identities.approve([held]), **more)))

    def do(self, step, *more, code=0, says=""):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = publish.main([step, "--record", self.w.record, *more], hub_for=lambda repo: github.GitHub(repo, "made-up", self.w.hub.url, self.w.hub.url))
        said = out.getvalue() + err.getvalue()
        self.assertEqual(got, code, said)
        self.assertIn(says, said)
        return said

    def begin(self, *more, code=0, says="", commit=None):
        return self.do("begin", "--repo", REPO, "--tag", TAG, "--commit", commit or self.w.commit, "--approved", self.approved, "--rehearsal", *more, code=code, says=says)

    def up_to(self, last):
        steps = [("begin", self.begin), ("tag", lambda: self.do("tag")), ("draft", lambda: self.do("draft")), ("build", lambda: self.do("build")), ("wait", lambda: (self.w.finish_build(), self.do("wait"))), ("keep", lambda: self.do("keep")),
                 ("inspect", lambda: self.do("inspect")), ("publish", lambda: self.do("publish", "--latest")), ("verify", lambda: self.do("verify"))]
        for name, step in steps:
            step()
            if name == last:
                return


class TheWay(Case):
    def test_from_the_commit_to_a_verdict(self):
        self.up_to("verify")
        self.w.finish_verify("pending")
        self.do("wait")
        said = self.do("verdict", code=publish.INCOMPLETE, says="VERDICT: INCOMPLETE")
        self.assertIn("Verify again after 2026-12-24T12:00:00Z", said)
        self.do("verify")
        self.w.finish_verify("passed")
        self.do("wait")
        self.do("verdict", says="VERDICT: PASSED")
        self.assertEqual(self.w.writes(), [("release", "create"), ("workflow", "run"), ("release", "edit"), ("workflow", "run"), ("workflow", "run")])
        self.assertEqual([v["verdict"] for v in self.w.held("verifications")], ["incomplete", "passed"])

    def test_no_test_gets_the_login(self):
        self.begin()
        self.assertEqual(len(self.tested), 2)
        for env in self.tested:
            self.assertFalse([k for k in env if "TOKEN" in k or "SECRET" in k])
        with open(os.path.join(self.w.record, "release.json"), encoding="utf-8") as f:
            self.assertNotIn("made-up", f.read())

    def test_each_step_needs_the_one_before(self):
        self.begin()
        for step, more in (("draft", ()), ("build", ()), ("wait", ()), ("keep", ()), ("inspect", ()), ("publish", ("--latest",)), ("verify", ()), ("verdict", ())):
            with self.subTest(step):
                self.do(step, *more, code=1)
        self.assertEqual(self.w.calls, [])

    def test_no_step_is_done_twice(self):
        self.up_to("publish")
        before = list(self.w.calls)
        for step, more in (("tag", ()), ("draft", ()), ("build", ()), ("build", ("--again",)), ("keep", ()), ("publish", ("--latest",))):
            with self.subTest(step):
                self.do(step, *more, code=1)
        self.do("begin", "--repo", REPO, "--tag", TAG, "--commit", self.w.commit, "--approved", self.approved, "--rehearsal", code=1)
        self.assertEqual(self.w.calls, before)


class Tooling(Case):
    def later(self):
        write_text(self.w.clone + "/script", "corrected")
        git("add", ".", cwd=self.w.clone)
        git("commit", "-q", "-m", "scripts", cwd=self.w.clone)
        git("push", "-q", "origin", "main", cwd=self.w.clone)
        return git("rev-parse", "HEAD", cwd=self.w.clone)

    def test_corrected_scripts_build_the_same_source(self):
        self.up_to("build")
        self.w.finish_build("failure")
        self.do("wait", code=1)
        self.do("tooling", "--commit", self.w.commit, code=1, says="nothing to change")
        new = self.later()
        self.do("build", "--again", code=1, says="main is at")
        self.do("tooling", "--commit", "b" * 40, code=1)
        self.assertEqual(self.w.held("tooling"), self.w.commit)
        self.do("tooling", "--commit", new)
        self.do("build")
        self.assertEqual([self.w.held("run")["inputs"][k] for k in ("expected_source_sha", "expected_tooling_sha")], [self.w.commit, new])
        self.w.finish_build()
        self.do("wait")
        self.do("keep")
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

    def test_scripts_that_do_not_follow_from_the_source(self):
        self.up_to("draft")
        git("checkout", "-q", "--orphan", "other", cwd=self.w.clone)
        git("commit", "-q", "--allow-empty", "-m", "other", cwd=self.w.clone)
        git("push", "-q", "--force", "origin", "other:main", cwd=self.w.clone)
        self.do("tooling", "--commit", git("rev-parse", "HEAD", cwd=self.w.clone), code=1, says="does not follow from")
        self.assertEqual(self.w.held("tooling"), self.w.commit)


class LostAnswers(Case):
    """The write was made, or was not, and nobody said which."""

    def test_the_tag(self):
        self.begin()
        real = publish.run

        def lost(argv, **how):
            said = real(argv, **how)
            if "push" in argv:
                raise Refused("no answer")
            return said
        with mock.patch.object(publish, "run", lost):
            self.do("tag", code=1, says="no answer")
        self.do("tag")
        self.assertEqual(git("rev-parse", "refs/tags/%s^{commit}" % TAG, cwd=self.w.remote), self.w.commit)

    def test_the_draft(self):
        self.up_to("tag")
        self.w.lose = ("release", "create")
        self.do("draft", code=1, says="no answer")
        self.do("draft")
        self.assertEqual((len(self.w.hub.releases), self.w.writes().count(("release", "create"))), (1, 1))

    def test_a_draft_that_was_not_made_is_not_made_again_by_itself(self):
        self.up_to("tag")
        self.w.lose = ("before", "release", "create")
        self.do("draft", code=1)
        self.do("draft", code=1, says="GitHub lists none")
        self.do("draft", "--again")
        self.assertEqual(len(self.w.hub.releases), 1)

    def test_the_run(self):
        self.up_to("draft")
        self.w.lose = ("workflow", "run")
        self.do("build", code=1, says="no answer")
        self.do("build")
        self.assertEqual((len(self.w.runs), self.w.held("run")["id"]), (1, 900))

    def test_a_run_that_did_not_start_is_not_started_again_by_itself(self):
        self.up_to("draft")
        self.w.lose = ("before", "workflow", "run")
        self.do("build", code=1)
        self.do("build", code=1, says="0 runs")
        self.assertEqual(self.w.runs, [])

    def test_the_publication(self):
        self.up_to("inspect")
        self.w.lose = ("release", "edit")
        self.do("publish", "--latest", code=1, says="no answer")
        self.do("publish", "--latest", says="is public since 2026-12-23T12:00:00Z")
        self.assertEqual(self.w.writes().count(("release", "edit")), 1)


class Refusals(Case):
    def test_begin(self):
        self.begin(commit="b" * 40, code=1)
        self.begin(commit=self.w.commit[:12], code=1)
        self.approve(source_sha="b" * 40)
        self.begin(code=1, says="the approved programs are those of")
        self.approve()
        self.w.push = False
        self.begin(code=1, says="may not write")
        self.w.push = True
        write_text(self.w.clone + "/more", "x")
        self.begin(code=1, says="not clean")
        os.remove(self.w.clone + "/more")
        self.do("begin", "--repo", REPO, "--tag", TAG, "--commit", self.w.commit, "--approved", self.approved, "--pr", "2", code=1, says="a rehearsal says --rehearsal")
        self.do("begin", "--repo", publish.documented.REPOSITORY, "--tag", TAG, "--commit", self.w.commit, "--approved", self.approved, "--rehearsal", code=1, says="the real repository")
        self.assertFalse(os.path.exists(self.w.record))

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

    def test_main_at_another_commit_stops_every_write(self):
        self.up_to("inspect")
        git("commit", "-q", "--allow-empty", "-m", "later", cwd=self.w.clone)
        git("push", "-q", "origin", "main", cwd=self.w.clone)
        before = list(self.w.calls)
        for step, more in (("check", ()), ("publish", ("--latest",)), ("inspect", ())):
            with self.subTest(step):
                self.do(step, *more, code=1, says="main is at")
        self.assertEqual(self.w.calls, before)

    def test_objects_of_somebody_else(self):
        self.begin()
        git("tag", "-a", TAG, "-m", "theirs", self.w.commit, cwd=self.w.remote)
        self.do("tag", code=1, says="not from this record")
        git("tag", "-d", TAG, cwd=self.w.remote)
        self.w.hub.release(TAG)
        self.do("tag", code=1, says="before its tag")
        self.w.hub.releases.clear()
        self.do("tag")
        self.w.hub.release(TAG, body="theirs")
        self.do("draft", code=1, says="not from this record")

    def test_a_changed_draft_stops_the_build_and_the_publication(self):
        self.up_to("draft")
        old = self.w.hub.releases.pop()
        self.w.hub.release(TAG, body=old["body"])
        self.do("build", code=1, says="the releases for v1.0.0 are")
        self.assertEqual(self.w.runs, [])

    def test_a_file_that_changes_after_the_inspection(self):
        self.up_to("inspect")
        self.w.hub.releases[0]["assets"][0]["digest"] = "sha256:" + "0" * 64
        self.do("publish", "--latest", code=1)
        self.assertTrue(self.w.hub.releases[0]["draft"])
        self.assertIsNone(self.w.held("inspected"))

    def test_a_program_that_was_not_tested(self):
        self.up_to("keep")
        path = os.path.join(self.w.record, "approved.json")
        with open(path, encoding="utf-8") as f:
            held = json.load(f)
        held["programs"]["linux-x64"]["libexec/nokori-meter/nokori"] = ["0" * 64]
        write_text(path, json.dumps(held))
        self.do("inspect", code=1, says="UNKNOWN  linux-x64")
        self.do("publish", "--latest", code=1)
        self.assertTrue(self.w.hub.releases[0]["draft"])

    def test_a_run_that_failed(self):
        self.up_to("build")
        self.w.finish_build("failure")
        self.do("wait", code=1, says="build (linux-x64) is failure")
        self.do("keep", code=1)
        self.do("build", code=1, says="with the owner's agreement")
        self.do("rerun")
        self.w.finish_build()
        self.do("wait", says="attempt 2, is good")
        self.do("keep")
        self.assertTrue(self.w.held("kept").endswith("-2"))

    def test_a_green_run_whose_jobs_are_not_all_there(self):
        for change in (lambda j: j.pop("build (linux-x64)"), lambda j: j.update(attach="skipped"), lambda j: j.update(verify="success"), lambda j: j.update(more="success"), lambda j: j.clear()):
            self.setUp()
            self.up_to("build")
            self.w.finish_build()
            change(self.w.jobs)
            self.do("wait", code=1, says="ended with success: ")
            self.do("keep", code=1)

    def test_files_of_another_run_are_not_kept_and_leave_nothing(self):
        self.up_to("build")
        self.w.finish_build()
        self.do("wait")
        path = os.path.join(self.w.artifacts[("900", "collection-1")], "collection.json")
        with open(path, encoding="utf-8") as f:
            held = json.load(f)
        for change in (dict(run=dict(held["run"], attempt=2)), dict(run=dict(held["run"], run=1)), dict(manifest_sha256="0" * 64), dict(state="candidate"), dict(tooling_sha="b" * 40)):
            with self.subTest(change):
                write_text(path, json.dumps(dict(held, **change)))
                self.do("keep", code=1, says="not that of this run")
                self.assertIsNone(self.w.held("kept"))
        missing = self.w.artifacts.pop(("900", "evidence-linux-x64-1"))
        write_text(path, json.dumps(held))
        self.do("keep", code=1, says="no artifact matches")
        self.assertFalse([n for n in os.listdir(self.w.record) if n.startswith("build-") and not n.endswith(".part")])
        self.w.artifacts[("900", "evidence-linux-x64-1")] = missing
        self.do("keep")

    def test_kept_files_that_changed(self):
        self.up_to("keep")
        bundle = os.path.join(self.w.record, self.w.held("kept"), "bundle")
        with open(os.path.join(bundle, "SHA256SUMS"), "a", encoding="utf-8") as f:
            f.write("\n")
        self.do("inspect", code=1)

    def test_the_latest_release_is_what_was_asked_for(self):
        self.up_to("inspect")
        self.do("publish", code=1, says="--latest")
        self.do("publish", "--latest", "--not-latest", code=1)
        self.w.hub.release("v2.0.0", draft=False)
        self.do("publish", "--latest", code=1, says="the latest release is v2.0.0")
        self.assertEqual(self.w.held("published"), "2026-12-23T12:00:00Z")

    def test_the_age_limit_is_waived_in_a_rehearsal_only(self):
        self.up_to("publish")
        record = os.path.join(self.w.record, "release.json")
        with open(record, encoding="utf-8") as f:
            held = json.load(f)
        with mock.patch.object(publish.documented, "REPOSITORY", REPO):
            write_text(record, json.dumps(dict(held, rehearsal=False, pr=2)))
            self.do("verify", "--waive-age", code=1, says="in a rehearsal only")
        write_text(record, json.dumps(held))
        self.do("verify", "--waive-age")
        self.assertEqual(self.w.held("run")["inputs"]["waive_age"], "true")

    def test_results_of_something_else_give_no_verdict(self):
        changes = {"another manifest": lambda t, f: f.update(manifest_sha256="0" * 64), "another target": lambda t, f: f.update(target="linux-x64"), "another time": lambda t, f: f.update(published_at="2026-12-22T00:00:00Z"),
                   "a verdict that its routes do not give": lambda t, f: f.update(verdict="passed"), "a route that failed": lambda t, f: f["routes"]["by hand"].update(state="failed"),
                   "a waiver that calls itself passed": lambda t, f: (f["routes"]["mise, no version"].update(state="passed"), f.update(verdict="passed", settings=published.WAIVED + " for one command"))}
        for name, change in changes.items():
            with self.subTest(name):
                self.setUp()
                self.up_to("verify")
                self.w.finish_verify("pending", change)
                self.do("wait")
                self.do("verdict", code=1)
                self.assertEqual(self.w.held("verifications"), [])

    def test_public_files_that_are_others_from_here(self):
        self.up_to("verify")
        self.w.finish_verify("passed")
        self.do("wait")
        with mock.patch.object(publish, "anonymous", lambda _url: b"other"):
            self.do("verdict", code=1, says="downloads from here as another file")

    def test_status_reads_and_judges_nothing(self):
        self.up_to("build")
        before = list(self.w.calls)
        said = self.do("status")
        for part in ("tag: {", "release 101: draft", "no file", "run 900 attempt 1", "main: " + self.w.commit):
            self.assertIn(part, said)
        self.assertEqual(self.w.calls, before)


if __name__ == "__main__":
    unittest.main()
