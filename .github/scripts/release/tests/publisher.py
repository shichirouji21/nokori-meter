"""What the tests of publish.py share: a release that goes its whole way on this machine, against GitHub's API over HTTP."""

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

REPO, TAG = "o/rehearsal", "v1.0.1"
# No setting of whoever runs this counts, not from a file and not from the environment.
GIT = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_COUNT": "0", "GIT_ALLOW_PROTOCOL": "file"}
BY = ("--authorization", "the owner, today")
DISPATCH = ("POST", "actions/workflows/release-binaries.yml/dispatches")
# The steps that write: what publish.py calls each write, and the request that it is.
WRITES = {"tag": [("tag object", ("POST", "git/tags")), ("tag", ("POST", "git/refs"))], "draft": [("draft", ("POST", "releases"))], "build": [("run", DISPATCH)], "rerun": [("rerun", ("POST", "actions/runs/900/rerun"))],
          "publish": [("publication", ("PATCH", "releases/101"))], "verify": [("run", DISPATCH)]}
ALL = [w for step in WRITES.values() for w in step]
RUN, GH = publish.run, publish.gh


class Killed(BaseException):
    """The end of the program at this point."""


def git(*argv, cwd=None):
    return subprocess.run(["git", *argv], cwd=cwd, env=dict(os.environ, **GIT), check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.decode().strip()


class World:
    """A clone, a remote that nothing may be sent to, GitHub, and the `gh` that downloads artifacts."""

    def __init__(self, directory):
        self.dir = directory
        self.clone, self.elsewhere, self.record = (os.path.join(directory, n) for n in ("clone", "elsewhere.git", "record"))
        os.mkdir(self.clone)
        git("init", "-q", "-b", "main", cwd=self.clone)
        git("config", "user.name", "Tag Ger", cwd=self.clone)
        git("config", "user.email", "tagger@invalid", cwd=self.clone)
        write_text(self.clone + "/CHANGELOG.md", "# Changelog\n\n## Unreleased\n\n## 1.0.1\n\nFirst.\n")
        self.commit = self.another("one")
        git("clone", "-q", "--bare", self.clone, self.elsewhere)
        git("remote", "add", "origin", self.elsewhere, cwd=self.clone)
        self.hub = FakeGitHub(REPO)
        self.hub.main, self.hub.more, self.runs = self.commit, self.more, self.hub.runs
        self.jobs, self.artifacts, self.name = {}, {}, REPO
        self.pull, self.waits = {"merged": True, "base": {"ref": "main"}, "head": {"sha": self.commit}}, 0

    def another(self, message):
        git("add", ".", cwd=self.clone)
        git("commit", "-q", "--allow-empty", "-m", message, cwd=self.clone)
        return git("rev-parse", "HEAD", cwd=self.clone)

    def more(self, h, method, path, _data):
        base = "/repos/" + REPO
        first = not h.path.count("&page=") or "&page=1&" in h.path + "&"
        if method != "GET":
            return False
        if path == "/user":
            answer = {"login": self.hub.login}
        elif path == base:
            answer = {"id": self.hub.id, "full_name": self.name, "default_branch": "main", "permissions": {"push": self.hub.push}}
        elif path == base + "/git/ref/heads/main":
            answer = {"ref": "refs/heads/main", "object": {"type": "commit", "sha": self.hub.main}}
        elif path.startswith(base + "/git/matching-refs/tags/"):
            answer = [{"ref": "refs/tags/" + n, "object": o} for n, o in self.hub.refs.items() if n.startswith(path.rsplit("/", 1)[1])]
        elif "/compare/" in path:
            old, new = (self.hub.main if c == "main" else c for c in path.rsplit("/", 1)[1].split("..."))
            follows = subprocess.run(["git", "merge-base", "--is-ancestor", old, new], cwd=self.clone).returncode == 0
            answer = {"status": "identical" if old == new else "ahead" if follows else "diverged", "merge_base_commit": {"sha": old if follows else "0" * 40}}
        elif path.startswith(base + "/pulls/"):
            answer = self.pull
        elif path == base + "/releases/latest":
            public = [r for r in self.hub.releases if not r["draft"] and r.get("latest", True)]
            if not public:
                return False
            answer = public[-1]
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

    def gh(self, *argv):
        option = lambda n: argv[argv.index(n) + 1]
        assert argv[:2] == ("run", "download") and option("-R") == "github.com/" + REPO, argv
        held = self.artifacts.get((argv[2], option("-n")))
        if held is None:
            raise Refused("no artifact matches " + option("-n"))
        shutil.copytree(held, option("-D"))
        return ""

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
        """What the platforms leave. `state` is that of the command without a version, for all or as {target: state}."""
        run = self.runs[-1]
        run.update(status="completed", conclusion="success")
        self.jobs = dict({n: "success" for n in publish.JOBS["verify-published"]}, draft="skipped", build="skipped", collect="skipped", attach="skipped")
        for target in TARGETS:
            last = {"state": state[target] if isinstance(state, dict) else state, "command": "x"}
            if last["state"] not in ("passed", published.SUPERSEDED):
                last["until"] = "2026-12-24T12:00:00Z"
            found = {"repository": REPO, "tag": TAG, "commit": self.commit, "manifest_sha256": self.held("manifest"), "target": target, "published_at": self.held("published"), "settings": "none of the client's settings changed",
                     "tooling_sha": run["inputs of the test"]["expected_tooling_sha"], "started on": {"ref": "refs/tags/" + run["head_branch"], "sha": run["head_sha"]},
                     "routes": {"by hand": {"state": "passed"}, "mise, fixed version": {"state": "passed"}, "mise, no version": last}}
            found["verdict"] = published.verdict(found["routes"])
            change(target, found)
            path = os.path.join(self.dir, "public-%d-%d" % (run["id"], run["run_attempt"]), target)
            write_text(path + "/public.json", json.dumps(found))
            self.artifacts[(str(run["id"]), "public-%s-%d" % (target, run["run_attempt"]))] = path

    def held(self, key):
        with open(os.path.join(self.record, "release.json"), encoding="utf-8") as f:
            return json.load(f).get(key)


class Case(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.w = World(os.path.realpath(d.name))
        self.addCleanup(self.w.hub.close)
        self.tested = []

        def run(argv, **how):
            if any(str(x).endswith(("selftest.py", "preflight.py")) for x in argv):
                self.tested.append(how.get("env"))
                return ""
            return RUN(argv, **how)
        public = lambda url: self.w.hub.data[next(a["id"] for r in self.w.hub.releases if not r["draft"] for a in r["assets"] if url.endswith("/%s/%s" % (TAG, a["name"])))]
        for patch in (mock.patch.object(publish, "CHECKOUT", self.w.clone), mock.patch.object(publish, "gh", self.w.gh), mock.patch.object(publish, "run", run), mock.patch.object(publish, "anonymous", public),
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
        if step in WRITES and "--authorization" not in more:
            more += BY
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = publish.main([step, "--record", self.w.record, *more], hub_for=lambda repo: github.GitHub(repo, "made-up", self.w.hub.url, self.w.hub.url))
        said = out.getvalue() + err.getvalue()
        self.assertEqual(got, code, said)
        self.assertIn(says, said)
        return said

    def refuses(self, step, *more, says=""):
        """The step ends with a refusal and has sent nothing."""
        before = self.w.hub.writes()
        said = self.do(step, *more, code=1, says=says)
        self.assertEqual(self.w.hub.writes(), before)
        return said

    def begin(self, *more, code=0, says="", commit=None):
        return self.do("begin", "--repo", REPO, "--tag", TAG, "--commit", commit or self.w.commit, "--approved", self.approved, "--rehearsal", *more, code=code, says=says)

    def way(self):
        """The steps to a verified release, with a build that fails once: (what it is called here, what happens before it, the step, what more it is told)."""
        fail, good, end = lambda: self.w.finish_build("failure"), self.w.finish_build, self.w.finish_verify
        return [("tag", None, "tag", ()), ("draft", None, "draft", ()), ("build", None, "build", ()), ("failed", fail, "wait", ()), ("rerun", None, "rerun", ()), ("wait", good, "wait", ()), ("keep", None, "keep", ()),
                ("inspect", None, "inspect", ()), ("publish", None, "publish", ("--latest",)), ("verify", None, "verify", ()), ("verified", end, "wait", ())]

    def lost_runner(self):
        self.w.finish_verify("passed")
        self.w.runs[-1]["conclusion"] = "failure"
        self.w.jobs["verify (linux-x64)"] = "failure"
        self.do("wait", code=1, says="verify (linux-x64) is failure")

    def up_to(self, last, short=True):
        """From the beginning to the end of a step. The short way has no failed build."""
        self.begin()
        for name, first, step, more in self.way() if last != "begin" else []:
            if short and name in ("failed", "rerun") and last != "failed":
                continue
            if first and not (last == "failed" and name == "wait"):
                first()
            self.do(step, *more, code=1 if name == "failed" else 0)
            if name == last:
                return
