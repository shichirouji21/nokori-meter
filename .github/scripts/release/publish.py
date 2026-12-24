"""Takes an accepted commit to a published release, one step for each command. docs/releasing.md says when to use
which, and what has to be authorized. The release workflow never runs this file.

  python3 publish.py begin  --record DIR --repo OWNER/NAME --tag vX.Y.Z --commit SHA --approved FILE
                            (--pr NUMBER | --rehearsal)
  python3 publish.py STEP   --record DIR
  python3 publish.py status (--record DIR | --repo OWNER/NAME --tag vX.Y.Z)

Steps that only read:   check, wait, keep, inspect, verdict, status, settle, tooling --commit SHA --decision TEXT
Steps that write, each with --authorization TEXT, which says who allowed it, when, and what:
                        tag, draft, build, rerun, publish (--latest | --not-latest), verify [--waive-age]
When the owner has decided that an open write is given up, or that a verification may run the files of the tag as they are
although the scripts were corrected:
                        abandon --decision TEXT, tagged --decision TEXT

Up to the publication, and in the look right after it, `main` has to be at the commit whose scripts the record names. Later
nothing asks where `main` is, nor which release is the latest: a verification starts on the release's tag, runs the
scripts of the commit that the record names, and only reads.

Every write goes to https://api.github.com/repos/OWNER/NAME and nowhere else: not through git's remotes, not through
the settings of `gh`, and not where a redirect leads. Before it is sent, everything that it rests on is looked at
again, and what is about to be written is saved in the record. It is sent once. If the answer does not come, or does
not show the result, the write stays open in the record, and no other step runs. `settle` then only looks: when
exactly what was to be written is there, it closes it. When it is not there, nobody can tell whether it still comes,
and the owner decides. GitHub has no transaction over several requests, so nobody else may change the tag or the
release meanwhile.

Your login is asked of `gh` each time. It is not put into the environment, and no test or script of a checkout gets it."""

import argparse
import contextlib
import datetime
import fcntl
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

import collect
import documented
import github
import identities
import package
import preflight
import published
from common import TARGETS, Refused, read_text, require, run, sha256_bytes, sha256_file, write_text

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKOUT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
HOST = "github.com"
# The exit status of `verdict`: 0 passed, 1 failed or refused, 3 to be repeated later, 4 final without having passed.
INCOMPLETE, SUPERSEDED = 3, 4
PLACEHOLDER = "WHO, WHEN, WHAT"
# What has to have run in each mode. Every other job has to be skipped.
JOBS = {"build-and-attach": ["preflight", "draft", "collect", "attach"] + ["build (%s)" % t for t in TARGETS],
        "verify-published": ["preflight", "public"] + ["verify (%s)" % t for t in TARGETS]}


# What a verification runs from the tagged commit, before it checks out the scripts that the record names. A correction of
# these files does not reach a tag that is there. A test compares the list with what decide.py imports.
TAGGED = (github.WORKFLOW,) + tuple(".github/scripts/release/%s.py" % n for n in ("common", "decide", "documented", "github"))
# The revision of the shared guidelines that this procedure follows. It goes into each record.
GUIDELINES = {"repository": "shichirouji21/agent-workspace", "commit": "c312aa25303e7e23ce51af5ad71133596b8d04f3",
              "paths": ["guidelines/release-assets-guidelines.md", "guidelines/readme-and-docs.md", "guidelines/release-publication-guidelines.md"]}


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def without_login(env):
    return {k: v for k, v in env.items() if not re.search(r"TOKEN|SECRET|PASSWORD|CREDENTIAL", k)}


def gh(*argv):
    """`gh` for this host, whatever the environment says about hosts and repositories. It only reads here."""
    env = {k: v for k, v in os.environ.items() if k not in ("GH_HOST", "GH_REPO", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")}
    return run(["gh", *argv], env=env)


def login():
    return gh("auth", "token", "--hostname", HOST).strip()


# ------------------------------------------------------------------ the record

class Record:
    def __init__(self, directory):
        self.dir, self.file = os.path.abspath(directory), os.path.join(os.path.abspath(directory), "release.json")
        require(os.path.isfile(self.file), "%s is no record; `begin` makes one" % self.dir)
        self.held = json.loads(read_text(self.file))

    def __getitem__(self, key):
        require(self.held.get(key) is not None, "the step that gives %r was not done" % key)
        return self.held[key]

    def get(self, key):
        return self.held.get(key)

    def note(self, **more):
        """Everything of one step at once: what is None is removed."""
        held = {k: v for k, v in dict(self.held, **more).items() if v is not None}
        part = self.file + ".part"
        write_text(part, json.dumps(held, indent=2, sort_keys=True) + "\n")
        os.replace(part, self.file)
        self.held = held


@contextlib.contextmanager
def alone(directory):
    """One command at a time works with a record."""
    require(os.path.isdir(directory), "%s is no record; `begin` makes one" % directory)
    with open(os.path.join(directory, "lock"), "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Refused("another publish.py is at work with %s" % directory)
        yield


# ------------------------------------------------------------------ what GitHub says now

class Remote:
    def __init__(self, record, hub):
        self.r, self.hub = record, hub

    def find(self, path):
        """GitHub's answer, or None when it says 404. Anything else is no answer."""
        status, _headers, body = self.hub.request("GET", "%s/repos/%s/%s" % (self.hub.api, self.hub.repo, path))
        if status == 404:
            return None
        if status != 200:
            raise github.NoAnswer("GitHub: GET %s answers %d" % (path, status))
        return json.loads(body)

    def home(self):
        found = self.hub.get("")
        require(found.get("full_name") == self.r["repo"] and found.get("default_branch") == "main", "GitHub answers for %s with the branch %s" % (found.get("full_name"), found.get("default_branch")))
        require((found.get("permissions") or {}).get("push") is True, "this login may not write to %s" % self.r["repo"])
        require(isinstance(found.get("id"), int) and self.r.get("repo id") in (None, found["id"]), "%s is another repository than at the beginning: %s" % (self.r["repo"], found.get("id")))
        return found["id"]

    def tip(self):
        ref = self.hub.get("git/ref/heads/main")
        require(ref.get("ref") == "refs/heads/main" and ref["object"]["type"] == "commit", "GitHub does not say where main is")
        return ref["object"]["sha"]

    def tags(self):
        """Refs that begin like the tag. An empty list is an answer; a failure is none."""
        found = self.hub.get("git/matching-refs/tags/" + self.r["tag"])
        require(isinstance(found, list), "GitHub's list of tags is no list")
        return [f for f in found if f["ref"] == "refs/tags/" + self.r["tag"]]

    def tag_object(self, sha):
        """What a tag object says, in the form of `tag_wanted`; None when there is none."""
        found = self.find("git/tags/" + sha)
        if found is None:
            return None
        by = found.get("tagger") or {}
        return {"tag": found.get("tag"), "object": found["object"]["sha"], "type": found["object"]["type"], "message": (found.get("message") or "").strip(),
                "tagger": {"name": by.get("name"), "email": by.get("email"), "date": by.get("date")}}

    def releases(self):
        return [x for x in self.hub.releases() if x["tag_name"] == self.r["tag"]]

    def integrated(self):
        """The repository, the branch and the pull request are as they have to be for this commit."""
        r = self.r
        self.home()
        tip = self.tip()
        require(tip == r["tooling"], "main is at %s, not at %s" % (tip, r["tooling"]))
        self.follows(r["tooling"])
        if not r.get("rehearsal"):
            pull = self.hub.get("pulls/%d" % r["pr"])
            require(pull.get("merged") is True and pull["base"]["ref"] == "main" and pull["head"]["sha"] == r["commit"],
                    "pull request %d is not the merged one of %s: merged %s, into %s, head %s" % (r["pr"], r["commit"], pull.get("merged"), pull["base"]["ref"], pull["head"]["sha"]))

    def follows(self, commit):
        """The scripts of the record are those of the released commit or of one that follows from it."""
        if commit != self.r["commit"]:
            way = self.hub.get("compare/%s...%s" % (self.r["commit"], commit))
            require(way.get("status") == "ahead" and way["merge_base_commit"]["sha"] == self.r["commit"], "%s does not follow from %s" % (commit, self.r["commit"]))

    def on_main(self, commit):
        """Whether main has this commit, wherever main is by now."""
        way = self.hub.get("compare/%s...main" % commit)
        return way.get("status") in ("ahead", "identical") and (way.get("merge_base_commit") or {}).get("sha") == commit

    def as_recorded(self, later=False):
        """Everything that was done is still so, nothing more is there, and nothing that was given up has come. With
        `later`, after a publication, the branch and the pull request are not asked for."""
        r = self.r
        require(not later or r.get("published"), "the release is not public")
        self.home() if later else self.integrated()
        found = self.tags()
        if r.get("tagged"):
            require([f["object"]["sha"] for f in found] == [r["tag object"]["sha"]], "the tag %s is not the one of this record" % r["tag"])
            self.same_tag_object(r["tag object"]["sha"], r["tag object"])
            self.hub.require_commit(r["tag"], r["commit"])
        else:
            require(not found, "the tag %s exists, and not from this record; look at `status`" % r["tag"])
        for given_up in r.get("abandoned") or []:
            if given_up["what"] == "run":
                late = [x["id"] for x in self.runs_of(given_up)]
            elif given_up["what"] == "rerun":
                late = self.later_attempts(given_up)
            else:
                continue  # a tag, a draft or a publication that comes late shows in what is compared here anyway
            require(not late, "a run that was given up has come: %s. The owner decides" % ", ".join(str(x) for x in late))
        releases = self.releases()
        if not r.get("release"):
            require(not releases, "a release for %s exists, and not from this record; look at `status`" % r["tag"])
            return None
        require([x["id"] for x in releases] == [r["release"]], "the releases for %s are %s, not %s" % (r["tag"], [x["id"] for x in releases], r["release"]))
        return self.same_release(self.hub.release(r["release"]), draft=not r.get("published"))

    def same_tag_object(self, sha, wanted):
        said = self.tag_object(sha)
        require(said is not None, "GitHub has no tag object %s" % sha)
        other = sorted(k for k in said if said[k] != wanted[k])
        require(not other, "the tag object %s has another %s" % (sha, ", ".join(other)))

    def same_release(self, found, draft):
        """The release of this record, with the accepted name and notes. Its files are looked at by `inspect`."""
        r = self.r
        require(found.get("id") == r["release"] and found.get("tag_name") == r["tag"], "release %s is for %s" % (found.get("id"), found.get("tag_name")))
        require(found.get("draft") is draft, "the release is %s, other than the record says" % ("a draft" if found.get("draft") else "public"))
        require(not found.get("prerelease"), "the release is marked as a prerelease")
        require(found.get("name") == name_of(r) and same_text(found.get("body"), notes_of(r)), "the release has another name or other notes than the accepted ones")
        if r.get("kept"):
            expected = files_of_kept(r)
        elif not r.get("run"):
            expected = {}
        else:
            return found  # the run may be sending files; `keep` and `inspect` look at them
        github.check_release(found, r["tag"], r["release"], expected, draft)
        return found

    def later_attempts(self, given_up):
        """The attempts of a run after the one that was to be run again, less those that this record began later."""
        held, ours = given_up["run"], [x["run"]["attempt"] for x in self.r.get("history") or [] if x["what"] == "rerun" and x["result"] == "done" and x["run"]["id"] == given_up["run"]["id"]]
        attempt = self.hub.get("actions/runs/%d" % held["id"])["run_attempt"]
        return ["attempt %d of the run %d" % (attempt, held["id"])] if attempt > max([held["attempt"]] + [n + 1 for n in ours]) else []

    def runs_of(self, begun):
        """The runs of one dispatch, by the value that stands for it. The day before is for clocks that differ."""
        return self.hub.runs(begun["inputs"], (published.instant(begun["at"]) - datetime.timedelta(days=1)).strftime("%Y-%m-%d"))


def name_of(r):
    return "Nokori Meter " + r["tag"]


def notes_of(r):
    return read_text(os.path.join(r.dir, "notes.md"))


def same_text(one, other):
    plain = lambda t: (t or "").replace("\r\n", "\n").strip()
    return plain(one) == plain(other) != ""


def files_of_kept(r):
    bundle = os.path.join(r.dir, r["kept"], "bundle")
    digests = github.files_of(bundle, r["tag"])
    require(digests["SHA256SUMS"] == r["manifest"], "the kept files changed")
    return digests


def nothing_open(r):
    begun = r.get("open")
    require(not begun, "the write %r of %s is open: nobody knows how it ended. Use `settle`" % ((begun or {}).get("what"), (begun or {}).get("at")))


def unchanged(r):
    """The clone and the record are as they were accepted."""
    package.check_source(CHECKOUT, r["tooling"])
    for file, digest in r["inputs"].items():
        path = os.path.join(r.dir, file)
        require(os.path.isfile(path) and sha256_file(path) == digest, "%s in the record changed" % file)
    if r.get("kept"):
        files_of_kept(r)


def ready(r, remote, later=False):
    """Nothing is open, and everything that a step rests on is as it was accepted."""
    nothing_open(r)
    unchanged(r)
    return remote.as_recorded(later)


def verifies(begun):
    """Whether a write starts a verification of what is public. Everything else belongs to the way to the publication."""
    return begun["what"] == "run" and begun["inputs"]["action"] == "verify-published" or begun["what"] == "rerun" and begun["run"]["mode"] == "verify-published"


# ------------------------------------------------------------------ the writes

def post(remote, method, path, content):
    """The only place that sends a write. One request to this repository; no redirect is followed, none is repeated."""
    url = "%s/repos/%s/%s" % (remote.hub.api, remote.r["repo"], path)
    return remote.hub.request(method, url, data=json.dumps(content).encode("utf-8"), content="application/json")


def send_tag_object(remote, begun):
    w = begun["wanted"]
    return post(remote, "POST", "git/tags", {"tag": w["tag"], "object": w["object"], "type": w["type"], "message": w["message"], "tagger": w["tagger"]})


def see_tag_object(remote, begun, answer):
    """By the id in the answer; without one, by the ids that git gives an object with this content."""
    ids = [answer["sha"]] if answer else tag_ids(begun["wanted"])
    for sha in ids:
        if remote.tag_object(sha) == begun["wanted"]:
            return {"tag object": dict(begun["wanted"], sha=sha)}
    raise Refused("GitHub shows no tag object with this content under %s. It may exist all the same" % " or ".join(ids))


def send_tag(remote, begun):
    return post(remote, "POST", "git/refs", {"ref": "refs/tags/" + remote.r["tag"], "sha": begun["sha"]})


def see_tag(remote, begun, _answer):
    found = remote.tags()
    require([(f["object"]["type"], f["object"]["sha"]) for f in found] == [("tag", begun["sha"])], "GitHub shows %s for the tag" % ([f["object"] for f in found] or "nothing"))
    remote.same_tag_object(begun["sha"], remote.r["tag object"])
    remote.hub.require_commit(remote.r["tag"], remote.r["commit"])
    return {"tagged": now()}


def send_draft(remote, begun):
    r = remote.r
    return post(remote, "POST", "releases", {"tag_name": r["tag"], "name": name_of(r), "body": notes_of(r), "draft": True, "prerelease": False, "generate_release_notes": False})


def see_draft(remote, begun, answer):
    """By the id in the answer; without one, the only release for the tag, when it is exactly this draft by this login."""
    r, found = remote.r, remote.releases()
    if answer:
        chosen = remote.hub.release(answer["id"])
        require(all(x["id"] == answer["id"] for x in found), "there are other releases for %s: %s" % (r["tag"], [x["id"] for x in found]))
    else:
        require(len(found) == 1, "GitHub lists %d releases for %s" % (len(found), r["tag"]))
        chosen = remote.hub.release(found[0]["id"])
        require((chosen.get("author") or {}).get("login") == begun["by"], "the release %s is by %s, not by %s" % (chosen["id"], (chosen.get("author") or {}).get("login"), begun["by"]))
    github.check_release(chosen, r["tag"], chosen["id"], {}, draft=True)
    require(chosen.get("name") == name_of(r) and same_text(chosen.get("body"), notes_of(r)), "the draft %s has another name or other notes" % chosen["id"])
    return {"release": chosen["id"]}


def starts_on(r, inputs):
    """The branch or tag, and the commit, that a run starts on: a build on main, a verification on the release's tag."""
    return {"ref": r["tag"], "head": r["commit"]} if inputs["action"] == "verify-published" else {"ref": "main", "head": inputs["expected_tooling_sha"]}


def the_run(remote, inputs, number):
    return remote.hub.run(inputs, run_id=number, **starts_on(remote.r, inputs))


def send_run(remote, begun):
    given = {k: v for k, v in begun["inputs"].items() if v}
    return post(remote, "POST", "actions/workflows/%s/dispatches" % os.path.basename(github.WORKFLOW), {"ref": starts_on(remote.r, begun["inputs"])["ref"], "inputs": given, "return_run_details": True})


def see_run(remote, begun, answer):
    """By the number in the answer; without one, by the value that stands for this dispatch. How far the run is, or
    what it has done to the draft, does not matter here."""
    number = (answer or {}).get("workflow_run_id")
    if number:
        found = the_run(remote, begun["inputs"], number)
    else:
        there = remote.runs_of(begun)
        require(len(there) == 1, "GitHub lists %d runs of this dispatch" % len(there))
        found = the_run(remote, begun["inputs"], there[0]["id"])
    before = remote.r.get("run")
    return {"run": {"id": found["id"], "inputs": begun["inputs"], "mode": begun["inputs"]["action"], "attempt": 1, "started on": {"ref": found["head_branch"], "sha": found["head_sha"]}}, "runs before": (remote.r.get("runs before") or []) + ([before] if before else [])}


def send_rerun(remote, begun):
    return post(remote, "POST", "actions/runs/%d/rerun" % begun["run"]["id"], {})


def see_rerun(remote, begun, _answer):
    held = begun["run"]
    found = the_run(remote, held["inputs"], held["id"])
    require(found["run_attempt"] == held["attempt"] + 1, "the run %d is at attempt %d; %d was to come" % (held["id"], found["run_attempt"], held["attempt"] + 1))
    return {"run": {"id": held["id"], "inputs": held["inputs"], "mode": held["mode"], "attempt": held["attempt"] + 1, "started on": held.get("started on")}}


def send_publication(remote, begun):
    # By the number of the release that was inspected, and nothing but its publication.
    return post(remote, "PATCH", "releases/%d" % begun["release"], {"draft": False, "make_latest": "true" if begun["latest"] else "false"})


def see_publication(remote, begun, _answer):
    r = remote.r
    found = remote.hub.release(begun["release"])
    remote.same_release(found, draft=False)
    published.instant(found.get("published_at"))
    remote.hub.compare(r["tag"], r["commit"], r["release"], os.path.join(r.dir, r["kept"], "bundle"), draft=False, say=lambda _line: None)
    # Recorded together with the publication, so that a comparison that never came to its end is not taken for a good one.
    return {"published": found["published_at"], "wanted latest": begun["latest"], "after the publication": {part: NOT_CONFIRMED for part in AFTER}}


# what it is called -> (send it, look whether exactly it is there, the answers that say it was done)
WRITES = {"tag object": (send_tag_object, see_tag_object, (201,)), "tag": (send_tag, see_tag, (201,)), "draft": (send_draft, see_draft, (201,)), "run": (send_run, see_run, (200, 204)),
          "rerun": (send_rerun, see_rerun, (201,)), "publication": (send_publication, see_publication, (200,))}


def filled_in(text):
    return bool(text and text.strip()) and text.strip() != PLACEHOLDER


def write(r, remote, a, what, tries=12, pause=5, **exact):
    """One write: saved, sent once, looked at, and closed only when exactly it is there."""
    nothing_open(r)
    require(filled_in(a.authorization), "a step that writes needs --authorization: who allowed it, when, and what")
    begun = dict(exact, what=what, at=now(), authorization=a.authorization.strip())
    r.note(open=begun)
    send, _see, good = WRITES[what]
    status, _headers, body = send(remote, begun)
    if 400 <= status < 500 and status != 408:
        # GitHub answered that it did not do it. This is the only answer that closes a write without its result.
        r.note(open=None, history=(r.get("history") or []) + [dict(begun, ended=now(), result="refused by GitHub with %d" % status)])
        raise Refused("GitHub refused the write %r with %d: %s. Nothing was written. A new try is a new write" % (what, status, body[:300].decode("utf-8", "replace")))
    require(status in good, "GitHub answers the write %r with %d; use `settle`" % (what, status))
    try:
        answer = json.loads(body) if body else {}
    except ValueError:
        raise Refused("GitHub's answer to the write %r cannot be read; use `settle`" % what)
    patiently(lambda: close(r, remote, answer), tries, pause)
    if what != "publication":  # `after_publication` compares more, and all of it
        patiently(lambda: undisturbed(r, remote, begun), tries, pause)


def patiently(look, tries, pause):
    """What was written may show only after some seconds. Looking again writes nothing."""
    for left in range(tries - 1, -1, -1):
        try:
            return look()
        except Refused:
            if not left:
                raise
            time.sleep(pause)


def undisturbed(r, remote, begun):
    """After a write: nothing else changed meanwhile."""
    try:
        ready(r, remote, later=verifies(begun))
    except Refused as e:
        raise Refused("the write %r was done and is recorded, but something else changed: %s" % (begun["what"], e))


def close(r, remote, answer=None):
    """The open write is there: its result is recorded and it is closed, in one saving."""
    begun = r["open"]
    result = see(remote, begun, answer or None)
    r.note(open=None, history=(r.get("history") or []) + [dict(begun, ended=now(), result="done")], **result)
    return result


def see(remote, begun, answer):
    try:
        return WRITES[begun["what"]][1](remote, begun, answer)
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise github.NoAnswer("GitHub's answer about the write %r cannot be read: %r" % (begun["what"], e))


def settle(r, remote, a):
    """Looks whether the open write was done, or once more at what was not good right after the publication. Reads only."""
    begun = r.get("open")
    if not begun and not_good(r):
        return after_publication(r, remote)
    require(begun, "no write is open")
    unchanged(r)
    remote.home()
    try:
        close(r, remote)
    except Refused as e:
        raise Refused("%s.\nThe write %r of %s stays open. That it is not there does not show that it was not done or does not still come. Look again later, or give this and `status` to the owner" % (e, begun["what"], begun["at"]))
    done = "the write %r of %s was done; it is closed" % (begun["what"], begun["at"])
    if begun["what"] == "publication":
        return done + "\n" + after_publication(r, remote)
    undisturbed(r, remote, begun)
    return done


def abandon(r, remote, a):
    """The owner has decided to give the open write up. What it was stays in the record, and it is looked for from then on."""
    begun = r.get("open")
    require(begun, "no write is open")
    require(filled_in(a.decision), "abandon needs --decision: who decided it after seeing `status`, when, and what")
    unchanged(r)
    remote.home()
    seen, inventory = None, status(r, remote, a)
    try:
        see(remote, begun, None)
    except github.NoAnswer:
        raise  # nobody has seen that it is not there
    except Refused as e:
        seen = str(e)
    require(seen, "the write was done; use `settle`")
    given_up = r.get("abandoned") or []
    file = "given-up-%d.txt" % (len(given_up) + 1)
    write_text(os.path.join(r.dir, file), inventory + "\n")
    r.note(open=None, abandoned=given_up + [dict(begun, ended=now(), decision=a.decision.strip(), seen=seen, inventory=file)])
    after = "Without a tag that names it, it has no effect if it still comes" if begun["what"] == "tag object" else "It is looked for before each write"
    return "given up: the write %r of %s. %s. Doing it anew is a new write with its own authorization" % (begun["what"], begun["at"], after)


# ------------------------------------------------------------------ steps

def scripts_at(commit):
    """This clone is at the commit, clean, and its scripts pass their tests, which they run without a login."""
    package.check_source(CHECKOUT, commit)
    clean = without_login(os.environ)
    run([sys.executable, "-B", os.path.join(HERE, "selftest.py")], env=clean)
    return clean


def begin(a, hub_for):
    require(re.fullmatch(r"v\d+\.\d+\.\d+", a.tag or "") and re.fullmatch(r"[0-9a-f]{40}", a.commit or ""), "begin needs --tag vX.Y.Z and --commit with all 40 digits")
    require(a.rehearsal == (a.repo != documented.REPOSITORY), "%s is %s" % (a.repo, "the real repository, not a rehearsal" if a.rehearsal else "not the real repository; a rehearsal says --rehearsal"))
    require(a.rehearsal != bool(a.pr) and (a.rehearsal or re.fullmatch(r"[1-9]\d*", a.pr)), "begin needs --pr, the number of the merged pull request, or --rehearsal")
    require(a.approved and os.path.isfile(a.approved), "begin needs --approved, the checksums of the tested programs")
    target = os.path.abspath(a.record)
    require(not os.path.lexists(target), "%s exists; a record is begun once" % a.record)
    approved = json.loads(read_text(a.approved))
    require((approved.get("tag"), approved.get("source_sha")) == (a.tag, a.commit), "the approved programs are those of %s at %s" % (approved.get("tag"), approved.get("source_sha")))
    clean = scripts_at(a.commit)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with tempfile.TemporaryDirectory(dir=os.path.dirname(target), prefix=".record-") as d:
        package.export(CHECKOUT, a.commit, "source", os.path.join(d, "source.tar.gz"))
        run(["tar", "-xzf", os.path.join(d, "source.tar.gz"), "-C", d], env=clean)
        run([sys.executable, "-B", os.path.join(HERE, "preflight.py"), "source", os.path.join(d, "source"), a.tag], env=clean)
        new = os.path.join(d, "record")
        os.mkdir(new, 0o700)
        write_text(os.path.join(new, "notes.md"), preflight.changelog_section(read_text(os.path.join(d, "source/CHANGELOG.md")), a.tag[1:]))
        shutil.copy(a.approved, os.path.join(new, "approved.json"))
        held = {"repo": a.repo, "tag": a.tag, "commit": a.commit, "tooling": a.commit, "rehearsal": a.rehearsal, "begun": now(), "guidelines": GUIDELINES, "inputs": {f: sha256_file(os.path.join(new, f)) for f in ("notes.md", "approved.json")}}
        if a.pr:
            held["pr"] = int(a.pr)
        write_text(os.path.join(new, "release.json"), json.dumps(held))
        r = Record(new)
        remote = Remote(r, hub_for(a.repo))
        r.note(**{"repo id": remote.home()})
        remote.as_recorded()
        try:
            os.rename(new, target)
        except OSError as e:
            raise Refused("the record cannot be put at %s: %s" % (target, e))
    return "begun in %s: %s at %s for %s%s" % (target, a.tag, a.commit, a.repo, ", a rehearsal" if a.rehearsal else "")


def check(r, remote, a):
    ready(r, remote, later=bool(r.get("published")))
    return "GitHub, this clone and the record agree"


def tooling(r, remote, a):
    """From now on the scripts of a later commit of main are used, when the owner has agreed to them. The released source
    stays, and so do the files that a verification runs from the tag."""
    nothing_open(r)
    require(re.fullmatch(r"[0-9a-f]{40}", a.commit or ""), "--commit needs all 40 digits of the commit with the reviewed scripts")
    require(filled_in(a.decision), "tooling needs --decision: who agreed to the scripts of this commit, when, and what")
    require(r["tagged"] and a.commit != r["tooling"], "before the tag, and for the same scripts, there is nothing to change")
    require(not r.get("run") or r["run"].get("conclusion"), "the run %s is not finished" % (r.get("run") or {}).get("id"))
    scripts_at(a.commit)
    before, r.held["tooling"] = r["tooling"], a.commit
    if r.get("published"):
        remote.follows(a.commit)
        require(remote.on_main(a.commit), "%s is not on main" % a.commit)
        remote.as_recorded(later=True)
    else:
        remote.as_recorded()
    other = [f for f in run(["git", "-C", CHECKOUT, "diff", "--name-only", r["commit"], a.commit, "--", *TAGGED]).split("\n") if f]
    r.note(tooling=a.commit, inspected=None, run=None, **{"tooling before": (r.get("tooling before") or []) + [before], "runs before": (r.get("runs before") or []) + ([r["run"]] if r.get("run") else []),
                                                          "tooling decision": a.decision.strip(), "other than tagged": other or None, "tagged decision": None})
    said = "the scripts are those of %s; the released source stays %s" % (a.commit, r["commit"])
    if other:
        said += "\nA verification runs these files from the tag, where they are not corrected: %s.%s" % (", ".join(other), "" if r.get("published") else "\n`publish` waits for the owner's decision about that: tagged --decision")
    return said


def tagged(r, remote, a):
    """The owner has decided that a verification may run the files of the tag as they are."""
    require(r.get("other than tagged"), "the scripts of the record change nothing that is run from the tag")
    require(filled_in(a.decision), "tagged needs --decision: who decided it, when, and what")
    r.note(**{"tagged decision": a.decision.strip()})
    return "noted: %s run from the tag as they are" % ", ".join(r["other than tagged"])


def tagger():
    """Who tags: what git is configured with. Nothing is made up."""
    found = {}
    for key in ("name", "email"):
        p = subprocess.run(["git", "-C", CHECKOUT, "config", "user." + key], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        value = p.stdout.decode("utf-8", "replace").strip()
        require(p.returncode == 0 and value and not re.search(r"[<>\n]", value), "git has no usable user.%s; ask the owner" % key)
        found[key] = value
    return dict(found, date=now())


def tag_ids(wanted):
    """The ids that git gives a tag object with this content, with and without a line end after the message."""
    seconds = int(published.instant(wanted["tagger"]["date"]).timestamp())
    head = "object %s\ntype %s\ntag %s\ntagger %s <%s> %d +0000\n\n%s" % (wanted["object"], wanted["type"], wanted["tag"], wanted["tagger"]["name"], wanted["tagger"]["email"], seconds, wanted["message"])
    ids = []
    for text in (head + "\n", head):
        p = subprocess.run(["git", "hash-object", "-t", "tag", "--stdin", "--literally"], input=text.encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        require(p.returncode == 0, "git cannot name a tag object: %s" % p.stderr.decode("utf-8", "replace"))
        ids.append(p.stdout.decode().strip())
    return ids


def tag(r, remote, a):
    """Two writes: the annotated tag object, which nobody sees, and the ref that makes it public."""
    require(not r.get("tagged"), "the tag is made")
    ready(r, remote)
    if not r.get("tag object"):
        write(r, remote, a, "tag object", wanted={"tag": r["tag"], "object": r["commit"], "type": "commit", "message": name_of(r), "tagger": tagger()})
    remote.same_tag_object(r["tag object"]["sha"], r["tag object"])
    write(r, remote, a, "tag", sha=r["tag object"]["sha"])
    return "%s names %s by the tag object %s, and it is public" % (r["tag"], r["commit"], r["tag object"]["sha"])


def draft(r, remote, a):
    require(r["tagged"] and not r.get("release"), "the draft is made")
    ready(r, remote)
    write(r, remote, a, "draft", by=remote.hub.me())
    return "the empty draft of %s is %s; it is not public" % (r["tag"], r["release"])


def dispatch(r, remote, a, action, waive=False):
    given = {"action": action, "release_tag": r["tag"], "expected_source_sha": r["commit"], "expected_tooling_sha": r["tooling"], "expected_release_id": "", "expected_manifest_sha256": "", "waive_age": "false"}
    if action == "build-and-attach":
        given["expected_release_id"] = str(r["release"])
    else:
        given["expected_manifest_sha256"], given["waive_age"] = r["manifest"], "true" if waive else "false"
    given["request"] = github.request_of(secrets.token_hex(4), given)
    write(r, remote, a, "run", inputs=given)
    return "started the run %s" % r["run"]["id"]


def build(r, remote, a):
    require(not r.get("kept"), "the files are built and kept")
    before = r.get("run")
    require(not before or before["mode"] == "build-and-attach" and before.get("conclusion") == "failure", "the run %s is not finished, or it was good" % (before or {}).get("id"))
    ready(r, remote)
    number = remote.hub.draft(r["tag"], r["commit"])
    require(number == r["release"], "the empty draft is %s, not %s" % (number, r["release"]))
    return dispatch(r, remote, a, "build-and-attach")


def verify(r, remote, a):
    require(r["published"], "the release is not public")
    require(not a.waive_age or r.get("rehearsal"), "the age limit is waived in a rehearsal only")
    before = r.get("run")
    require(not before or before.get("conclusion"), "the run %s is not finished" % (before or {}).get("id"))
    ready(r, remote, later=True)
    return dispatch(r, remote, a, "verify-published", a.waive_age)


def rerun(r, remote, a):
    held = r["run"]
    require(held.get("conclusion") == "failure", "only a run that failed is run again")
    ready(r, remote, later=held["mode"] == "verify-published")
    if held["mode"] == "build-and-attach":
        require(remote.hub.draft(r["tag"], r["commit"]) == r["release"], "the draft changed")
    found = the_run(remote, held["inputs"], held["id"])
    require((found["run_attempt"], found["status"]) == (held["attempt"], "completed"), "the run %s is at attempt %s, %s" % (held["id"], found["run_attempt"], found["status"]))
    write(r, remote, a, "rerun", run=held)
    return "started all jobs of the run %s again, as attempt %d" % (held["id"], r["run"]["attempt"])


def wait(r, remote, a, pause=20, limit=4 * 3600):
    nothing_open(r)
    held, end = r["run"], time.time() + limit
    while True:
        found = the_run(remote, held["inputs"], held["id"])
        require(found["run_attempt"] == held["attempt"], "the run %s is at attempt %s, and the record at %s" % (held["id"], found["run_attempt"], held["attempt"]))
        if found["status"] == "completed":
            break
        require(time.time() < end, "the run %s does not end" % held["id"])
        time.sleep(pause)
    jobs, page = {}, 1
    while True:
        listed = remote.hub.get("actions/runs/%s/attempts/%d/jobs?per_page=100&page=%d" % (held["id"], held["attempt"], page))["jobs"]
        if not listed:
            break
        jobs.update((j["name"], j["conclusion"]) for j in listed)
        page += 1
    needed = JOBS[held["mode"]]
    wrong = sorted("%s is %s" % (n, jobs.get(n)) for n in needed if jobs.get(n) != "success") + sorted("%s is %s" % (n, c) for n, c in jobs.items() if n not in needed and c != "skipped")
    good = found["conclusion"] == "success" and not wrong
    r.note(run=dict(held, conclusion="success" if good else "failure", jobs=jobs))
    require(good, "the run %s, attempt %d, ended with %s: %s" % (held["id"], held["attempt"], found["conclusion"], "; ".join(wrong)))
    return "the run %s, attempt %d, is good: %s" % (held["id"], held["attempt"], ", ".join(needed))


def finished(r, mode):
    nothing_open(r)
    held = r["run"]
    require(held["mode"] == mode and held.get("conclusion") == "success", "the last run is no good one of %s; `wait` says how it ended" % mode)
    return held


def fetch_artifacts(r, held, directory, names):
    """The artifacts of one attempt in a new directory, which has its name only when all of them are there."""
    part = directory + ".part"
    require(not os.path.lexists(directory), "%s exists" % directory)
    shutil.rmtree(part, ignore_errors=True)
    for name, place in names.items():
        gh("run", "download", str(held["id"]), "-R", "%s/%s" % (HOST, r["repo"]), "-n", "%s-%d" % (name, held["attempt"]), "-D", os.path.join(part, place))
    return part


def keep(r, remote, a):
    """The trusted files of the build, kept before anything is public."""
    require(not r.get("kept"), "the files are kept in %s" % r.get("kept"))
    held = finished(r, "build-and-attach")
    ready(r, remote)
    directory = os.path.join(r.dir, "build-%s-%d" % (held["id"], held["attempt"]))
    part = fetch_artifacts(r, held, directory, dict({"release-bundle": "bundle", "collection": "collection"}, **{"evidence-" + t: "evidence/" + t for t in TARGETS}))
    digests = collect.check_bundle(os.path.join(part, "bundle"), r["tag"])
    found, manifest = json.loads(read_text(os.path.join(part, "collection/collection.json"))), sha256_file(os.path.join(part, "bundle/SHA256SUMS"))
    wanted = {"tag": r["tag"], "state": "tagged", "source_sha": r["commit"], "tooling_sha": r["tooling"], "archives": digests, "manifest_sha256": manifest,
              "run": {"repository": r["repo"], "run": held["id"], "attempt": held["attempt"], "mode": held["mode"]}}
    wrong = sorted(k for k, v in wanted.items() if found.get(k) != v)
    require(not wrong, "the collection is not that of this run: %s" % ", ".join(wrong))
    os.replace(part, directory)
    kept = os.path.basename(directory)
    r.note(kept=kept, manifest=manifest, inputs=dict(r["inputs"], **{kept + "/collection/collection.json": sha256_file(os.path.join(directory, "collection/collection.json"))}))
    return "%s\nSHA256SUMS itself: %s\nkept in %s" % (read_text(os.path.join(directory, "bundle/SHA256SUMS")).rstrip(), manifest, directory)


def inspect(r, remote, a):
    """The draft is the kept files, and the programs in them are ones that were tested."""
    nothing_open(r)
    require(not r.get("published"), "the release is public; `verify` checks it")
    r.note(inspected=None)
    ready(r, remote)
    bundle, lines = os.path.join(r.dir, r["kept"], "bundle"), []
    remote.hub.compare(r["tag"], r["commit"], r["release"], bundle, draft=True, say=lines.append)
    lines += identities.check(json.loads(read_text(os.path.join(r.dir, "approved.json"))), bundle, r["tag"])
    ready(r, remote)
    write_text(os.path.join(r.dir, "inspected.txt"), "\n".join(lines) + "\n")
    r.note(inspected={"at": now(), "release": r["release"], "manifest": r["manifest"], "tooling": r["tooling"]})
    return "\n".join(lines + ["the draft is the kept files, and every program in them was tested"])


def publish(r, remote, a):
    require(a.latest != a.not_latest, "say --latest for the newest stable version, --not-latest for any other")
    require(not r.get("published"), "the release is public")
    nothing_open(r)
    require(not r.get("other than tagged") or r.get("tagged decision"), "a verification will run %s from the tag, without the correction. The owner decides whether to publish: tagged --decision" % ", ".join(r.get("other than tagged") or []))
    seen = r["inspected"]
    require((seen["release"], seen["manifest"], seen["tooling"]) == (r["release"], r["manifest"], r["tooling"]), "something else was inspected")
    inspect(r, remote, a)
    write(r, remote, a, "publication", release=r["release"], latest=a.latest)
    return after_publication(r, remote)


def latest_is_as_wanted(r, remote):
    latest = (remote.find("releases/latest") or {}).get("tag_name")
    require((latest == r["tag"]) == r["wanted latest"], "the latest release is %s" % latest)


# What is compared right after the publication -> how. Later steps do not ask for either again.
AFTER = {"nothing else changed": ready, "the latest release": latest_is_as_wanted}
GOOD, NOT_CONFIRMED = "good", "not confirmed: the comparison did not come to its end"


def after_publication(r, remote, tries=12, pause=5):
    """Compares all of AFTER that is not known to be good, whatever the first finding is, and keeps each result."""
    for part in not_good(r):
        try:
            patiently(lambda: AFTER[part](r, remote), tries, pause)
            found = GOOD
        except Refused as e:
            found = str(e)
        r.note(**{"after the publication": dict(r["after the publication"], **{part: found})})
    wrong = [r["after the publication"][part] for part in not_good(r)]
    require(not wrong, "the release is public since %s, but %s. The owner decides" % (r["published"], "; ".join(wrong)))
    return "%s is public since %s, with the kept files; the latest release is %s" % (r["tag"], r["published"], r["tag"] if r["wanted latest"] else "another one, as asked for")


def not_good(r):
    held = r.get("after the publication") or {}
    return [part for part in AFTER if held.get(part, GOOD) != GOOD]


def said_after(r):
    """A line for each thing that was not good right after the publication. It stops no step; the owner has to know."""
    return ["AFTER THE PUBLICATION, %s: %s" % (part, r["after the publication"][part]) for part in not_good(r)]


def verdict(r, remote, a):
    """What the last verification found on each platform, and the public files once more from here. Only results that
    were made for this release, by the scripts that the record names and by a run on the release's tag count."""
    held = finished(r, "verify-published")
    ready(r, remote, later=True)
    directory = os.path.join(r.dir, "public-%s-%d" % (held["id"], held["attempt"]))
    if not os.path.isdir(directory):
        os.replace(fetch_artifacts(r, held, directory, {"public-" + t: t for t in TARGETS}), directory)
    start = starts_on(r, held["inputs"])
    lines, verdicts, until = ["%s is public since %s" % (r["tag"], r["published"]), "the run %s, attempt %d, started on %s at %s and ran the scripts of %s" % (held["id"], held["attempt"], start["ref"], start["head"], r["tooling"])], {}, []
    waived = held["inputs"]["waive_age"] == "true"
    for target in TARGETS:
        found = json.loads(read_text(os.path.join(directory, target, "public.json")))
        wanted = {"repository": r["repo"], "tag": r["tag"], "commit": r["commit"], "manifest_sha256": r["manifest"], "target": target, "published_at": r["published"],
                  "tooling_sha": r["tooling"], "started on": {"ref": "refs/tags/" + start["ref"], "sha": start["head"]}}
        wrong = sorted(k for k, v in wanted.items() if found.get(k) != v)
        require(not wrong, "the result for %s is about something else: %s" % (target, ", ".join("%s is %s" % (k, json.dumps(found.get(k), sort_keys=True)) for k in wrong)))
        said = published.verdict(found["routes"])
        changed = found["settings"].startswith(published.WAIVED)
        lifted = found["routes"]["mise, no version"]["state"] == "passed, not as written"
        require(found["verdict"] == said and changed == lifted and changed <= waived, "the result for %s contradicts itself or its run" % target)
        verdicts[target] = said
        for name, route in found["routes"].items():
            ends = [route[k] for k in ("until", "as written from") if k in route]
            until += ends
            lines.append("%-11s %-10s %-20s %s%s" % (target, said, name, route["state"], "".join(", until " + e for e in ends) + ("; " + route["reason"] if route["state"] != "passed" and route.get("reason") else "")))
    for name, digest in files_of_kept(r).items():
        got = sha256_bytes(anonymous("https://%s/%s/releases/download/%s/%s" % (HOST, r["repo"], r["tag"], name)))
        require(got == digest, "%s downloads from here as another file: %s" % (name, got))
    said = published.combined(list(verdicts.values()))
    result = {"run": held["id"], "attempt": held["attempt"], "verdict": said, "platforms": verdicts, "until": max(until) if until else None, "tooling": r["tooling"], "started on": {"ref": start["ref"], "sha": start["head"]}}
    r.note(verifications=[v for v in r.get("verifications") or [] if (v["run"], v["attempt"]) != (held["id"], held["attempt"])] + [result])
    lines.append("the public files are the kept ones, also from here")
    lines += said_after(r)
    explained, code = {
        "passed": ("PASSED", 0),
        "incomplete": ("INCOMPLETE. The command without a version did not run as written on every platform. Verify again after %s, without a waiver" % (max(until) if until else "the limit"), INCOMPLETE),
        "superseded": ("SUPERSEDED. By hand and with a version the release installs. The command without a version installs a newer release, so for this one it is not applicable, and never will be", SUPERSEDED)}[said]
    return "\n".join(lines + ["VERDICT: " + explained]), code


def anonymous(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "nokori-meter-release"}), timeout=300) as answer:
        require(answer.status == 200, "%s answers %d" % (url, answer.status))
        return answer.read()


def status(r, remote, a):
    """What is recorded and what is there. Nothing is judged and nothing is changed."""
    lines = ["recorded: " + json.dumps(r.held, sort_keys=True)] if isinstance(r, Record) else ["no record"]
    if r.get("open"):
        lines.append("OPEN: the write %r of %s" % (r["open"]["what"], r["open"]["at"]))
    lines += said_after(r)
    lines.append("guidelines: %(repository)s at %(commit)s" % GUIDELINES)
    lines.append("repository: %s" % remote.hub.get("").get("id"))
    lines.append("main: " + remote.tip())
    lines += ["tag: " + json.dumps(t, sort_keys=True) for t in remote.tags()] or ["tag: none"]
    found = remote.releases()
    for x in found:
        lines.append("release %s: %s, by %s, published %s, name %r, notes with the checksum %s" % (x["id"], "draft" if x["draft"] else "public", (x.get("author") or {}).get("login"), x.get("published_at"), x.get("name"),
                                                                                             sha256_bytes((x.get("body") or "").encode("utf-8"))))
        lines += ["  %s, %s bytes, %s, %s" % (f["name"], f["size"], f["state"], f.get("digest")) for f in x["assets"]] or ["  no file"]
    lines += [] if found else ["release: none"]
    for x in remote.hub.get("actions/workflows/%s/runs?event=workflow_dispatch&per_page=20&page=1" % os.path.basename(github.WORKFLOW))["workflow_runs"]:
        lines.append("run %s attempt %s: %s, %s, %s, at %s by %s" % (x["id"], x["run_attempt"], x["display_title"], x["status"], x["conclusion"], x["head_sha"], x.get("head_branch")))
    return "\n".join(lines)


STEPS = {f.__name__: f for f in (check, tooling, tagged, tag, draft, build, rerun, wait, keep, inspect, publish, verify, verdict, settle, abandon)}


def parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=["begin", "status"] + list(STEPS))
    for name in ("record", "repo", "tag", "commit", "pr", "approved", "authorization", "decision"):
        ap.add_argument("--" + name)
    for name in ("rehearsal", "latest", "not-latest", "waive-age"):
        ap.add_argument("--" + name, action="store_true")
    return ap


def main(argv=None, hub_for=lambda repo: github.GitHub(repo, login())):
    a = parser().parse_args(argv)
    try:
        if a.step == "status":
            require(bool(a.record) != bool(a.repo and a.tag), "status needs --record, or --repo and --tag when there is no record")
            r = Record(a.record) if a.record else {"repo": a.repo, "tag": a.tag}
            print(status(r, Remote(r, hub_for(r["repo"])), a))
            return 0
        require(a.record, "--record is needed")
        if a.step == "begin":
            print(begin(a, hub_for))
            return 0
        with alone(a.record):
            r = Record(a.record)
            said = STEPS[a.step](r, Remote(r, hub_for(r["repo"])), a)
        text, code = said if isinstance(said, tuple) else (said, 0)
        print(text)
        return code
    except Refused as e:
        print("publish: refused: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
