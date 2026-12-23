"""Takes an accepted commit to a published release, one step for each command. docs/releasing.md says when to use
which, and what has to be authorized. The release workflow never runs this file.

  python3 publish.py begin   --record DIR --repo OWNER/NAME --tag vX.Y.Z --commit SHA --pr NUMBER --approved FILE
                             [--rehearsal]
  python3 publish.py STEP    --record DIR

Steps that only read:   check, wait, keep, inspect, verdict, status, tooling --commit SHA
Steps that write:       tag, draft, build, rerun, publish (--latest | --not-latest), verify [--waive-age]

DIR is made by `begin` and holds the record. Before a step writes, it looks at GitHub again and refuses when anything
is not as the record says. It then notes that it has begun, writes once, and looks at the result. When the answer to
a write was lost, the same command looks for what it began: it adopts exactly that, and writes nothing a second time.
A step that fails leaves no result behind that a later step could take for its own.

Your login is asked of `gh` each time. It is not put into the environment, and no test or script of a checkout gets it."""

import argparse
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
INCOMPLETE = 3
# What has to have run in each mode. Every other job has to be skipped.
JOBS = {"build-and-attach": ["preflight", "draft", "collect", "attach"] + ["build (%s)" % t for t in TARGETS],
        "verify-published": ["preflight", "public"] + ["verify (%s)" % t for t in TARGETS]}


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def without_login(env):
    return {k: v for k, v in env.items() if not re.search(r"TOKEN|SECRET|PASSWORD|CREDENTIAL", k)}


def gh(*argv):
    return run(["gh", *argv])


# ------------------------------------------------------------------ the record

class Record:
    def __init__(self, directory):
        self.dir, self.file = os.path.abspath(directory), os.path.join(os.path.abspath(directory), "release.json")
        require(os.path.isfile(self.file), "%s is no record; `begin` makes one" % self.dir)
        self.held = json.loads(read_text(self.file))

    def __getitem__(self, key):
        require(key in self.held, "the step that gives %r was not done" % key)
        return self.held[key]

    def get(self, key):
        return self.held.get(key)

    def note(self, **more):
        self.held.update(more)
        self.save()

    def forget(self, *keys):
        for key in keys:
            self.held.pop(key, None)
        self.save()

    def save(self):
        part = self.file + ".part"
        write_text(part, json.dumps(self.held, indent=2, sort_keys=True) + "\n")
        os.replace(part, self.file)


# ------------------------------------------------------------------ what GitHub says now

class Remote:
    def __init__(self, record, hub):
        self.r, self.hub = record, hub

    def tip(self):
        ref = self.hub.get("git/ref/heads/main")
        require(ref.get("ref") == "refs/heads/main" and ref["object"]["type"] == "commit", "GitHub does not say where main is")
        return ref["object"]["sha"]

    def tags(self):
        """Refs that begin like the tag. An empty list is an answer; a failure is none."""
        found = self.hub.get("git/matching-refs/tags/" + self.r["tag"])
        require(isinstance(found, list), "GitHub's list of tags is no list")
        return [f for f in found if f["ref"] == "refs/tags/" + self.r["tag"]]

    def releases(self):
        return [x for x in self.hub.releases() if x["tag_name"] == self.r["tag"]]

    def integrated(self):
        """The repository, the branch and the pull request are as they have to be for this commit."""
        r, home = self.r, self.hub.get("")
        require(home.get("full_name") == r["repo"] and home.get("default_branch") == "main", "GitHub answers for %s with the branch %s" % (home.get("full_name"), home.get("default_branch")))
        require((home.get("permissions") or {}).get("push") is True, "this login may not write to %s" % r["repo"])
        tip = self.tip()
        require(tip == r["tooling"], "main is at %s, not at %s" % (tip, r["tooling"]))
        if r["tooling"] != r["commit"]:
            way = self.hub.get("compare/%s...%s" % (r["commit"], r["tooling"]))
            require(way.get("status") == "ahead" and way["merge_base_commit"]["sha"] == r["commit"], "%s does not follow from %s" % (r["tooling"], r["commit"]))
        if not r["rehearsal"]:
            pull = self.hub.get("pulls/%d" % r["pr"])
            require(pull.get("merged") is True and pull["base"]["ref"] == "main" and pull["head"]["sha"] == r["commit"],
                    "pull request %d is not the merged one of %s: merged %s, into %s, head %s" % (r["pr"], r["commit"], pull.get("merged"), pull["base"]["ref"], pull["head"]["sha"]))

    def as_recorded(self):
        """Everything that the record says was done is still so, and nothing more."""
        self.integrated()
        r = self.r
        if r.get("tagged"):
            self.hub.require_commit(r["tag"], r["commit"])
        else:
            require(not self.tags(), "the tag %s exists, and not from this record; look at `status`" % r["tag"])
        found = self.releases()
        if not r.get("release"):
            require(not found, "a release for %s exists, and not from this record; look at `status`" % r["tag"])
            return None
        require([x["id"] for x in found] == [r["release"]], "the releases for %s are %s, not %s" % (r["tag"], [x["id"] for x in found], r["release"]))
        require(found[0]["draft"] is not bool(r.get("published")), "the release is %s, other than the record says" % ("a draft" if found[0]["draft"] else "public"))
        return found[0]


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
    require(a.rehearsal or re.fullmatch(r"[1-9]\d*", a.pr or ""), "begin needs --pr, the number of the merged pull request")
    require(a.approved and os.path.isfile(a.approved), "begin needs --approved, the checksums of the tested programs")
    approved = json.loads(read_text(a.approved))
    require((approved.get("tag"), approved.get("source_sha")) == (a.tag, a.commit), "the approved programs are those of %s at %s" % (approved.get("tag"), approved.get("source_sha")))
    clean = scripts_at(a.commit)
    with tempfile.TemporaryDirectory() as d:
        package.export(CHECKOUT, a.commit, "source", os.path.join(d, "source.tar.gz"))
        run(["tar", "-xzf", os.path.join(d, "source.tar.gz"), "-C", d], env=clean)
        run([sys.executable, "-B", os.path.join(HERE, "preflight.py"), "source", os.path.join(d, "source"), a.tag], env=clean)
        notes = preflight.changelog_section(read_text(os.path.join(d, "source/CHANGELOG.md")), a.tag[1:])
    held = {"repo": a.repo, "tag": a.tag, "commit": a.commit, "tooling": a.commit, "pr": int(a.pr) if a.pr else None, "rehearsal": a.rehearsal, "begun": now(), "verifications": []}
    Remote(held, hub_for(a.repo)).as_recorded()
    os.makedirs(os.path.dirname(os.path.abspath(a.record)), exist_ok=True)
    try:
        os.mkdir(a.record)
    except FileExistsError:
        raise Refused("%s exists; a record is begun once" % a.record)
    shutil.copy(a.approved, os.path.join(a.record, "approved.json"))
    write_text(os.path.join(a.record, "notes.md"), notes)
    write_text(os.path.join(a.record, "release.json"), json.dumps(held, indent=2, sort_keys=True) + "\n")
    return "begun in %s: %s at %s for %s%s" % (os.path.abspath(a.record), a.tag, a.commit, a.repo, ", a rehearsal" if a.rehearsal else "")


def check(r, remote, a):
    remote.as_recorded()
    return "GitHub is as the record says"


def tooling(r, remote, a):
    """From now on the workflow and scripts of a later commit of main are used. The released source stays."""
    require(re.fullmatch(r"[0-9a-f]{40}", a.commit or ""), "--commit needs all 40 digits of the commit with the reviewed scripts")
    require(r["tagged"] and a.commit != r["tooling"], "before the tag, and for the same scripts, there is nothing to change")
    scripts_at(a.commit)
    before, r.held["tooling"] = r["tooling"], a.commit
    remote.as_recorded()
    r.held["tooling before"] = (r.get("tooling before") or []) + [before]
    r.forget("run", "run begun", "attempts before", "inspected")
    return "the scripts are those of %s; the released source stays %s" % (a.commit, r["commit"])


def tag(r, remote, a):
    require(not r.get("tagged"), "the tag is made")
    remote.integrated()
    there = remote.tags()
    if there:
        require(r.get("tag begun"), "the tag %s exists, and not from this record; look at `status`" % r["tag"])
    else:
        require(not remote.releases(), "a release for %s exists before its tag" % r["tag"])
        # A tag that an earlier try left in this clone is used only when it is the right one.
        local = subprocess.run(["git", "-C", CHECKOUT, "rev-parse", "--verify", "--quiet", "refs/tags/%s^{commit}" % r["tag"]], stdout=subprocess.PIPE)
        if local.returncode != 0:
            run(["git", "-C", CHECKOUT, "tag", "-a", r["tag"], "-m", "Nokori Meter %s" % r["tag"], r["commit"]])
        named = run(["git", "-C", CHECKOUT, "rev-parse", "refs/tags/%s^{commit}" % r["tag"]]).strip()
        kind = run(["git", "-C", CHECKOUT, "cat-file", "-t", "refs/tags/" + r["tag"]]).strip()
        require((named, kind) == (r["commit"], "tag"), "this clone has another tag %s: a %s of %s" % (r["tag"], kind, named))
        r.note(**{"tag begun": now()})
        run(["git", "-C", CHECKOUT, "push", "origin", "refs/tags/" + r["tag"]])
    remote.hub.require_commit(r["tag"], r["commit"])
    ours = run(["git", "-C", CHECKOUT, "rev-parse", "refs/tags/" + r["tag"]]).strip()
    require([t["object"]["sha"] for t in remote.tags()] == [ours], "the tag %s on GitHub is not the one of this clone" % r["tag"])
    r.note(tagged=now())
    return "%s names %s, and it is public" % (r["tag"], r["commit"])


def draft(r, remote, a, pause=5):
    require(r["tagged"] and not r.get("release"), "the draft is made")
    remote.integrated()
    remote.hub.require_commit(r["tag"], r["commit"])
    notes = read_text(os.path.join(r.dir, "notes.md"))
    if not remote.releases():
        require(not r.get("draft begun") or a.again, "a draft was begun at %s and GitHub lists none. It may only be slow: ask again in a minute. If there is none after that, say --again" % r.get("draft begun"))
        r.note(**{"draft begun": now()})
        gh("release", "create", r["tag"], "-R", r["repo"], "--draft", "--verify-tag", "--title", "Nokori Meter " + r["tag"], "--notes-file", os.path.join(r.dir, "notes.md"))
    require(r.get("draft begun"), "a release for %s exists, and not from this record; look at `status`" % r["tag"])
    for _ in range(24):
        if remote.releases():
            break
        time.sleep(pause)  # GitHub lists a new draft only after some seconds
    number = remote.hub.draft(r["tag"], r["commit"])
    body = (remote.hub.release(number).get("body") or "").replace("\r\n", "\n").strip()
    require(body == notes.strip(), "the draft %s has other notes" % number)
    r.note(release=number)
    return "the empty draft of %s is %s; it is not public" % (r["tag"], number)


def inputs_of(r, action, waive=False):
    given = {"action": action, "release_tag": r["tag"], "expected_source_sha": r["commit"], "expected_tooling_sha": r["tooling"], "expected_release_id": "", "expected_manifest_sha256": "", "waive_age": "false"}
    if action == "build-and-attach":
        given["expected_release_id"] = str(r["release"])
    else:
        given["expected_manifest_sha256"], given["waive_age"] = r["manifest"], "true" if waive else "false"
    return given


def dispatch(r, remote, given, pause=5):
    """Starts one run, or finds the one that was begun with the same inputs. Returns its number and inputs."""
    begun = r.get("run begun")
    if not begun or {k: v for k, v in begun["inputs"].items() if k != "request"} != given:
        given = dict(given, request=github.request_of(secrets.token_hex(4), given))
        begun = {"inputs": given, "since": now()}
        r.note(**{"run begun": begun})
        flags = [x for k, v in given.items() if v for x in ("-f", "%s=%s" % (k, v))]
        said = gh("workflow", "run", os.path.basename(github.WORKFLOW), "-R", r["repo"], "--ref", "main", *flags)
        address = re.search(r"/actions/runs/([1-9]\d*)\s*$", said.strip())
        if address:
            found = remote.hub.run(given, r["tooling"], run_id=address.group(1))
            r.forget("run begun")
            return {"id": found["id"], "inputs": given}
    for tries in range(12):
        try:
            found = remote.hub.run(begun["inputs"], r["tooling"], since=begun["since"])
            r.forget("run begun")
            return {"id": found["id"], "inputs": begun["inputs"]}
        except Refused as e:
            if tries == 11 or not str(e).startswith("0 runs"):
                raise
            time.sleep(pause)


def build(r, remote, a):
    require(not r.get("kept"), "the files are built and kept")
    remote.as_recorded()
    before = r.get("run")
    require(not before or before["mode"] == "build-and-attach" and before.get("conclusion") not in (None, "success"), "the run %s is not finished, or it was good" % (before or {}).get("id"))
    require(not before or a.again, "the run %s failed; with the owner's agreement use `rerun`, or --again for another run" % (before or {}).get("id"))
    number = remote.hub.draft(r["tag"], r["commit"])
    require(number == r["release"], "the empty draft is %s, not %s" % (number, r["release"]))
    r.note(run=dict(dispatch(r, remote, inputs_of(r, "build-and-attach")), mode="build-and-attach"))
    return "started the run %s" % r["run"]["id"]


def verify(r, remote, a):
    require(r["published"], "the release is not public")
    require(not a.waive_age or r["rehearsal"], "the age limit is waived in a rehearsal only")
    remote.as_recorded()
    before = r.get("run")
    require(not before or before.get("conclusion") is not None, "the run %s is not finished" % (before or {}).get("id"))
    r.note(run=dict(dispatch(r, remote, inputs_of(r, "verify-published", a.waive_age)), mode="verify-published"))
    return "started the run %s" % r["run"]["id"]


def rerun(r, remote, a):
    held = r["run"]
    require(held.get("conclusion") not in (None, "success"), "only a run that failed is run again")
    remote.as_recorded()
    if held["mode"] == "build-and-attach":
        require(remote.hub.draft(r["tag"], r["commit"]) == r["release"], "the draft changed")
    gh("run", "rerun", str(held["id"]), "-R", r["repo"])
    r.note(run={k: v for k, v in held.items() if k in ("mode", "id", "inputs")}, **{"attempts before": max(held["attempt"], r.get("attempts before") or 0)})
    return "started all jobs of the run %s again" % held["id"]


def wait(r, remote, a, pause=20, limit=4 * 3600):
    held, end = r["run"], time.time() + limit
    while True:
        found = remote.hub.run(held["inputs"], r["tooling"], run_id=str(held["id"]))
        if found["status"] == "completed" and found["run_attempt"] > (r.get("attempts before") or 0):
            break
        require(time.time() < end, "the run %s does not end" % held["id"])
        time.sleep(pause)
    attempt, jobs, page = found["run_attempt"], {}, 1
    while True:
        listed = remote.hub.get("actions/runs/%s/attempts/%d/jobs?per_page=100&page=%d" % (held["id"], attempt, page))["jobs"]
        if not listed:
            break
        jobs.update((j["name"], j["conclusion"]) for j in listed)
        page += 1
    needed = JOBS[held["mode"]]
    wrong = sorted("%s is %s" % (n, jobs.get(n)) for n in needed if jobs.get(n) != "success") + sorted("%s is %s" % (n, c) for n, c in jobs.items() if n not in needed and c != "skipped")
    r.note(run=dict(held, attempt=attempt, conclusion="success" if found["conclusion"] == "success" and not wrong else "failure", jobs=jobs), **{"attempts before": 0})
    require(r["run"]["conclusion"] == "success", "the run %s, attempt %d, ended with %s: %s" % (held["id"], attempt, found["conclusion"], "; ".join(wrong)))
    return "the run %s, attempt %d, is good: %s" % (held["id"], attempt, ", ".join(needed))


def finished(r, mode):
    held = r["run"]
    require(held["mode"] == mode and held.get("conclusion") == "success", "the last run is no good one of %s; `wait` says how it ended" % mode)
    return held


def fetch_artifacts(r, held, directory, names):
    """The artifacts of one attempt in a new directory, which has its name only when all of them are there."""
    part = directory + ".part"
    require(not os.path.lexists(directory), "%s exists" % directory)
    shutil.rmtree(part, ignore_errors=True)
    for name, place in names.items():
        gh("run", "download", str(held["id"]), "-R", r["repo"], "-n", "%s-%d" % (name, held["attempt"]), "-D", os.path.join(part, place))
    return part


def keep(r, remote, a):
    """The trusted files of the build, kept before anything is public."""
    require(not r.get("kept"), "the files are kept in %s" % r.get("kept"))
    held = finished(r, "build-and-attach")
    directory = os.path.join(r.dir, "build-%s-%d" % (held["id"], held["attempt"]))
    part = fetch_artifacts(r, held, directory, dict({"release-bundle": "bundle", "collection": "collection"}, **{"evidence-" + t: "evidence/" + t for t in TARGETS}))
    digests = collect.check_bundle(os.path.join(part, "bundle"), r["tag"])
    found, manifest = json.loads(read_text(os.path.join(part, "collection/collection.json"))), sha256_file(os.path.join(part, "bundle/SHA256SUMS"))
    wanted = {"tag": r["tag"], "state": "tagged", "source_sha": r["commit"], "tooling_sha": r["tooling"], "archives": digests, "manifest_sha256": manifest,
              "run": {"repository": r["repo"], "run": held["id"], "attempt": held["attempt"], "mode": held["mode"]}}
    wrong = sorted(k for k, v in wanted.items() if found.get(k) != v)
    require(not wrong, "the collection is not that of this run: %s" % ", ".join(wrong))
    os.replace(part, directory)
    r.note(kept=os.path.basename(directory), manifest=manifest)
    return "%s\nSHA256SUMS itself: %s\nkept in %s" % (read_text(os.path.join(directory, "bundle/SHA256SUMS")).rstrip(), manifest, directory)


def bundle_of(r):
    bundle = os.path.join(r.dir, r["kept"], "bundle")
    collect.check_bundle(bundle, r["tag"])
    require(sha256_file(os.path.join(bundle, "SHA256SUMS")) == r["manifest"], "the kept files changed")
    return bundle


def inspect(r, remote, a):
    """The draft is the kept files, and the programs in them are ones that were tested."""
    r.forget("inspected")
    require(not r.get("published"), "the release is public; `verify` checks it")
    remote.as_recorded()
    bundle, lines = bundle_of(r), []
    remote.hub.compare(r["tag"], r["commit"], r["release"], bundle, draft=True, say=lines.append)
    lines += identities.check(json.loads(read_text(os.path.join(r.dir, "approved.json"))), bundle, r["tag"])
    write_text(os.path.join(r.dir, "inspected.txt"), "\n".join(lines) + "\n")
    r.note(inspected=now())
    return "\n".join(lines + ["the draft is the kept files, and every program in them was tested"])


def publish(r, remote, a):
    require(a.latest != a.not_latest, "say --latest for the newest stable version, --not-latest for any other")
    require(not r.get("published"), "the release is public")
    found = remote.releases()
    if not (r.get("publish begun") and len(found) == 1 and found[0]["id"] == r["release"] and found[0]["draft"] is False):
        require(r["inspected"], "inspect the draft first")
        inspect(r, remote, a)
        r.note(**{"publish begun": now()})
        gh("release", "edit", r["tag"], "-R", r["repo"], "--draft=false", "--latest" if a.latest else "--latest=false")
    remote.hub.compare(r["tag"], r["commit"], r["release"], bundle_of(r), draft=False, say=lambda _line: None)
    latest = remote.hub.get("releases/latest").get("tag_name")
    published_at = remote.hub.release(r["release"]).get("published_at")
    published.instant(published_at)
    r.note(published=published_at, latest=latest)
    require((latest == r["tag"]) == a.latest, "the release is public, but the latest release is %s" % latest)
    return "%s is public since %s, with the kept files; the latest release is %s" % (r["tag"], published_at, latest)


def verdict(r, remote, a):
    """What the last verification found on each platform, and the public files once more from here."""
    held = finished(r, "verify-published")
    directory = os.path.join(r.dir, "public-%s-%d" % (held["id"], held["attempt"]))
    if not os.path.isdir(directory):
        os.replace(fetch_artifacts(r, held, directory, {"public-" + t: t for t in TARGETS}), directory)
    lines, verdicts, until = [], set(), []
    for target in TARGETS:
        found = json.loads(read_text(os.path.join(directory, target, "public.json")))
        wanted = {"repository": r["repo"], "tag": r["tag"], "commit": r["commit"], "manifest_sha256": r["manifest"], "target": target, "published_at": r["published"]}
        wrong = sorted(k for k, v in wanted.items() if found.get(k) != v)
        require(not wrong, "the result for %s is about something else: %s" % (target, ", ".join(wrong)))
        said = published.verdict(found["routes"])
        require(found["verdict"] == said and (said == "incomplete" or not found["settings"].startswith(published.WAIVED)), "the result for %s contradicts itself" % target)
        verdicts.add(said)
        for name, route in found["routes"].items():
            until += [route[k] for k in ("until", "as written from") if k in route]
            lines.append("%-11s %-10s %-20s %s%s" % (target, said, name, route["state"], "".join(", until " + route[k] for k in ("until", "as written from") if k in route)))
    bundle = bundle_of(r)
    for name, digest in dict(collect.check_bundle(bundle, r["tag"]), SHA256SUMS=r["manifest"]).items():
        got = sha256_bytes(anonymous("https://github.com/%s/releases/download/%s/%s" % (r["repo"], r["tag"], name)))
        require(got == digest, "%s downloads from here as another file: %s" % (name, got))
    said = "passed" if verdicts == {"passed"} else "incomplete"
    r.note(verifications=r["verifications"] + [{"run": held["id"], "attempt": held["attempt"], "verdict": said, "until": max(until) if until else None}])
    lines.append("the public files are the kept ones, also from here")
    lines.append("VERDICT: %s" % (said.upper() if said == "passed" else "INCOMPLETE. The command without a version did not run as written on every platform. Verify again after %s, without a waiver" % max(until)))
    return "\n".join(lines), 0 if said == "passed" else INCOMPLETE


def anonymous(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "nokori-meter-release"}), timeout=300) as answer:
        require(answer.status == 200, "%s answers %d" % (url, answer.status))
        return answer.read()


def status(r, remote, a):
    """What is recorded and what is there. Nothing is judged."""
    lines = ["recorded: " + json.dumps(r.held, sort_keys=True)]
    lines.append("main: " + remote.tip())
    lines += ["tag: " + json.dumps(t) for t in remote.tags()] or ["tag: none"]
    for x in remote.releases():
        lines.append("release %s: %s, published %s" % (x["id"], "draft" if x["draft"] else "public", x.get("published_at")))
        lines += ["  %s, %s bytes, %s, %s" % (f["name"], f["size"], f["state"], f.get("digest")) for f in x["assets"]] or ["  no file"]
    if not remote.releases():
        lines.append("release: none")
    for x in remote.hub.get("actions/workflows/%s/runs?event=workflow_dispatch&per_page=20&page=1" % os.path.basename(github.WORKFLOW))["workflow_runs"]:
        lines.append("run %s attempt %s: %s, %s, %s, at %s" % (x["id"], x["run_attempt"], x["display_title"], x["status"], x["conclusion"], x["head_sha"]))
    return "\n".join(lines)


STEPS = {f.__name__: f for f in (check, tooling, tag, draft, build, rerun, wait, keep, inspect, publish, verify, verdict, status)}


def login():
    return run(["gh", "auth", "token"]).strip()


def main(argv=None, hub_for=lambda repo: github.GitHub(repo, login())):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=["begin"] + list(STEPS))
    ap.add_argument("--record", required=True)
    for name in ("repo", "tag", "commit", "pr", "approved"):
        ap.add_argument("--" + name)
    for name in ("rehearsal", "again", "latest", "not-latest", "waive-age"):
        ap.add_argument("--" + name, action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.step == "begin":
            print(begin(a, hub_for))
            return 0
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
