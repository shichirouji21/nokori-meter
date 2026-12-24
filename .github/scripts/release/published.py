"""Verifies a published release from outside: what anybody can download and install, on this platform.

  python3 published.py look    --repo OWNER/NAME --tag vX.Y.Z --commit SHA --manifest SHA256 --out FILE
      the state of the release on GitHub: public, for that commit, exactly the files of the kept manifest
  python3 published.py install --repo OWNER/NAME --tag vX.Y.Z --commit SHA --manifest SHA256 --state-of-release FILE
                               --source CHECKOUT --tooling-sha SHA --tools DIR --evidence DIR [--waive-age]
      installs by the documented commands, by hand and with mise, and checks what they install

MANIFEST is the checksum of SHA256SUMS that was kept before the release was published. Everything is measured
against it, so files that merely agree with each other do not pass. `install` has no token and builds nothing. The
result names the commit of the scripts that ran and the ref and commit that the run was started on.

By hand and with a version, a command installs this release or fails. A command without a version installs what mise
chooses, and that is judged by itself (`unpinned_state`):
  passed                      it chose this release, and what it installed is the kept archive
  pending                     mise holds this release back because it is young, whether it says so or takes an older one
  superseded                  it chose a newer release than this one, and that will not change
  failed                      everything else, an older release after the limit included
What it chose instead of this release is not run: nothing here is known about it.

--waive-age allows the limit to be lifted for that one command, in a rehearsal repository only. The command runs as
written first. Only when the route is pending does it run once more without the limit, and the result says so."""

import argparse
import datetime
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time

import archive
import collect
import documented
import github
import package
import pins
import runtime
import verify
from common import TARGETS, Refused, fetch, host_target, read_text, require, sha256_file, write_json, write_text

UTC = datetime.timezone.utc
AGE_LIMIT = re.compile(r"no versions found for (\S+) matching minimum_release_age \((\d+)h\): it hid \d+ releases?, the newest being (\S+) \(released ")
UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
SUPERSEDED = "superseded / not applicable"
ROUTES = ("by hand", "mise, fixed version", "mise, no version")
# The first release that has these files. v1.0.0 has an archive for Intel Macs as well, and scripts of its own.
FIRST = (1, 0, 1)
WAIVED = "MISE_MINIMUM_RELEASE_AGE=0s"
LIMIT_WAIT = 20 * 60
CHECKOUT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


# ------------------------------------------------------------------ calculations

def instant(text):
    require(isinstance(text, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", text), "no time of publication: %r" % (text,))
    try:
        return datetime.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        raise Refused("no time of publication: %r" % text)


def stamp(when):
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def number(version):
    """A version as numbers. Another form cannot be put in an order here."""
    require(isinstance(version, str) and re.fullmatch(r"(0|[1-9]\d{0,8})(\.(0|[1-9]\d{0,8})){2}", version), "not a version X.Y.Z: %r" % (version,))
    return tuple(map(int, version.split(".")))


def span(text):
    """A length of time as mise writes it. It also takes dates and longer units, which are not judged here."""
    found = re.fullmatch(r"(\d{1,6})([smhdw])", text or "")
    require(found, "the age limit %r of mise is in a form that is not read here" % (text,))
    return datetime.timedelta(seconds=int(found.group(1)) * UNITS[found.group(2)])


def refusal(output, repo):
    """(the newest version that mise held back, the limit that it names), when it refused because of an age."""
    said = AGE_LIMIT.search(" ".join(output.split()))
    require(said, "mise failed, and not because of the age of a release:\n%s" % output[-1500:])
    require(said.group(1) == "github:" + repo, "mise speaks of %s, not of %s" % (said.group(1), repo))
    return said.group(3), datetime.timedelta(hours=int(said.group(2)))


def unpinned_state(version, published_at, limit, asked_at, chosen=None, hidden=None, named=None):
    """The state of the command without a version, from what one run observed and from nothing else.

    `limit` is mise's age limit and `asked_at` the time at which the command was started. Either mise `chosen` a version,
    or it refused: then `hidden` is the newest version that it held back, and `named` the limit that it gave. Returns
    (state, reason, the time when the limit ends or None); a failure is a refusal."""
    published = instant(published_at)
    require(published <= asked_at + datetime.timedelta(minutes=10), "the release is published in the future: %s" % published_at)
    require((chosen is None) != (hidden is None), "mise chose a version or refused, not both and not neither")
    this, ends = number(version), published + limit
    young = "%s was published at %s, and mise holds a release back for %s" % (version, published_at, limit)
    if chosen is not None:
        if number(chosen) == this:
            return "passed", "mise chose %s" % version, None
        if number(chosen) > this:
            return SUPERSEDED, "mise chose %s, which is newer than %s" % (chosen, version), None
        require(asked_at < ends, "mise chose %s, not %s, although the limit had ended at %s" % (chosen, version, stamp(ends)))
        return "pending", "mise chose the older %s; %s" % (chosen, young), ends
    require(named == limit, "mise names an age limit of %s, and %s was expected" % (named, limit))
    require(number(hidden) >= this, "mise holds back %s as the newest version, not %s" % (hidden, version))
    require(asked_at < ends, "mise holds %s back although the limit had ended at %s" % (version, stamp(ends)))
    return "pending", "mise refused, with %s as the newest version that it holds back; %s" % (hidden, young), ends


def verdict(routes):
    """What one platform found: "passed" only when all three routes ran as they are written; "incomplete" while one is
    pending or did not run as written; "superseded" when only the one without a version was, which is final."""
    require(set(routes) == set(ROUTES), "not every route was tried")
    require(all(routes[r]["state"] == "passed" for r in ROUTES[:2]), "a route failed")
    states = {"passed": "passed", "pending": "incomplete", "passed, not as written": "incomplete", SUPERSEDED: "superseded"}
    last = routes[ROUTES[2]]["state"]
    require(last in states, "a route failed")
    return states[last]


def combined(verdicts):
    """The verdict of a release from those of its platforms: the first of these that one of them has."""
    require(verdicts and all(v in ("failed", "incomplete", "superseded", "passed") for v in verdicts), "not every platform has a verdict")
    return next(v for v in ("failed", "incomplete", "superseded", "passed") if v in verdicts)


# ------------------------------------------------------------------ the release on GitHub

def look(hub, tag, commit, manifest):
    hub.require_commit(tag, commit)
    release = hub.get("releases/tags/" + tag)
    names = sorted([package.asset_name(tag, t) for t in TARGETS] + ["SHA256SUMS"])
    digests = {a.get("name"): str(a.get("digest")).replace("sha256:", "", 1) for a in release.get("assets") or []}
    require(number(tag[1:]) >= FIRST, "%s was made and is verified by its own scripts; these are for v%d.%d.%d and later, which have no archive for Intel Macs" % ((tag,) + FIRST))
    require(sorted(digests) == names, "the release holds %s" % (", ".join(sorted(map(str, digests))) or "nothing"))
    github.check_release(release, tag, release.get("id"), digests, draft=False)
    require(digests["SHA256SUMS"] == manifest, "SHA256SUMS on GitHub is %s, not the kept one, %s" % (digests["SHA256SUMS"], manifest))
    instant(release.get("published_at"))
    return {"id": release["id"], "tag": tag, "commit": commit, "published_at": release["published_at"], "digests": digests}


# ------------------------------------------------------------------ installing

def contents(tree):
    """{path: (mode, checksum)} of the files of a tree; what mise keeps beside them at the top does not count."""
    return {f: (m, sha256_file(os.path.join(tree, f))) for f, m in verify.entries(tree).items() if not re.fullmatch(r"\.mise[^/]*", f)}


def shell(command, home, path, env, cwd):
    """A command in an environment made from nothing: no token, no login, no configuration of anybody."""
    clean = dict({"HOME": home, "PATH": path, "TZ": "UTC", "NO_COLOR": "1", "TERM": "dumb"}, **env)
    p = subprocess.run(["/bin/bash", "-eo", "pipefail", "-c", command], env=clean, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900)
    return p.returncode, p.stdout.decode("utf-8", "replace")


class Session:
    """A shell that takes the blocks of a guide one after the other, as a reader pastes them. Between two blocks the
    caller can look at what the first one left, before the next one uses it."""

    def __init__(self, home, path, cwd, say, limit=900):
        self.say, self.limit = say, limit
        self.shell = subprocess.Popen(["/bin/bash", "--noprofile", "--norc"], env={"HOME": home, "PATH": path, "TZ": "UTC", "TERM": "dumb"}, cwd=cwd,
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.number = 0

    def paste(self, block):
        self.number += 1
        mark = "end-of-block-%d-%s" % (self.number, secrets.token_hex(8))
        self.shell.stdin.write(("%s\nprintf '\\n%%s %%d\\n' %s $?\n" % (block.rstrip("\n"), mark)).encode("utf-8"))
        self.shell.stdin.flush()
        watch = threading.Timer(self.limit, self.shell.kill)
        watch.start()
        output, status = [], None
        try:
            for line in self.shell.stdout:
                text = line.decode("utf-8", "replace")
                if text.startswith(mark + " "):
                    status = int(text.split()[1])
                    break
                output.append(text)
        finally:
            watch.cancel()
        self.say("block %d: exit status %s" % (self.number, status), block + "\n" + "".join(output))
        require(status == 0, "the documented commands ended with status %s:\n%s\n%s" % (status, block, "".join(output)[-1500:]))

    def close(self):
        self.shell.stdin.close()
        self.shell.stdout.close()
        try:
            self.shell.wait(10)
        except subprocess.TimeoutExpired:
            self.shell.kill()
            self.shell.wait()


class Install:
    def __init__(self, a, scratch, release, say):
        self.repo, self.tag, self.version, self.target = a.repo, a.tag, a.tag[1:], host_target()
        self.source, self.manifest, self.scratch, self.release, self.say = a.source, a.manifest, scratch, release, say
        self.tools = os.path.abspath(a.tools)
        self.trusted, self.waived = None, False

    def documented(self, where):
        return [documented.for_repository(b, self.repo) if documented.REPOSITORY in b else b for b in documented.commands(read_text(os.path.join(self.source, where[0])), where[1])]

    def one_command(self, where):
        blocks = self.documented(where)
        require(len(blocks) == 1 and len(blocks[0].splitlines()) == 1, "%s has more than one command under %r" % where)
        return blocks[0]

    def fresh(self, name):
        home = os.path.join(self.scratch, name)
        os.makedirs(os.path.join(home, "here"))
        return home

    def compare(self, tree, name):
        """An installed tree is, file for file, the trusted archive. Nothing of it has run yet."""
        require(self.trusted, "there is nothing to compare with")
        require(os.path.isdir(tree), "%s installed nothing at %s" % (name, tree))
        found = contents(tree)
        different = sorted(f for f in set(found) | set(self.trusted) if found.get(f) != self.trusted.get(f))
        require(not different, "%s installed something else than the archive: %s" % (name, ", ".join(different[:5])))

    def try_out(self, tree, name):
        """The checks of runtime.py on a copy of a compared tree."""
        base = os.path.join(self.scratch, "check " + name)
        os.makedirs(base)
        copy = os.path.join(base, "tree")
        shutil.copytree(tree, copy, ignore=shutil.ignore_patterns(".mise*"))
        for place, image in runtime.places(self.target):
            inside = os.path.join(base, place)
            os.makedirs(inside)
            with runtime.Place(place, image, base) as p:
                runtime.check_commands(p, inside, copy, self.version)
                runtime.check_trust(p, inside, copy)
                runtime.check_claude(p, inside, copy, self.target)

    def works(self, command, home):
        answer = subprocess.run([command, "--version"], env={"HOME": home, "PATH": "/usr/bin:/bin", "CLAUDE_SECURESTORAGE_CONFIG_DIR": ""}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        require((answer.returncode, answer.stdout) == (0, b"nokori %s\n" % self.version.encode()), "%s --version: %r" % (command, answer))

    def by_hand(self):
        """The guide's blocks: get and compare; unpack; link; run. What was downloaded is compared with the kept
        checksum before it is unpacked, and what was unpacked with the archive before any of it runs."""
        blocks = self.documented(documented.BY_HAND)
        require(len(blocks) == 4, "the guide installs by hand in %d blocks, not in four" % len(blocks))
        get, unpack, link, show = blocks
        require("curl " in get and "tar " not in get and "/bin/nokori" not in get, "the first block does more than get the files and compare them")
        require("tar " in unpack and "--version" not in get + unpack + link and "--version" in show, "a block before the last one runs the program")
        require(re.search(r"^version=%s$" % re.escape(self.version), get, re.M), "the guide at this commit is not for %s" % self.version)
        home = self.fresh("by hand")
        here, name = os.path.join(home, "here"), package.asset_name(self.tag, self.target)
        session = Session(home, "/usr/bin:/bin:/usr/sbin:/sbin", here, self.say)
        try:
            session.paste(get)
            digest = self.trust(here, name)
            session.paste(unpack)
            installed = os.path.join(home, ".local/opt/nokori-meter-" + self.version)
            self.compare(installed, "by hand")
            session.paste(link)
            command = os.path.join(home, ".local/bin/nokori")
            require(os.path.realpath(command) == os.path.realpath(os.path.join(installed, verify.LAUNCHER)), "the guide links %s" % os.path.realpath(command))
            session.paste(show)
        finally:
            session.close()
        self.works(command, home)
        self.try_out(installed, "by hand")
        return {"state": "passed", "command": "\n".join(blocks), "archive": name, "sha256": digest, "programs": {p: self.trusted[p][1] for p in (verify.LAUNCHER, verify.PROGRAM)}}

    def trust(self, here, name):
        """The files as they were downloaded are the ones that were kept before the publication. Only then is the
        archive unpacked, for the comparison of everything that is installed."""
        sums, file = os.path.join(here, "SHA256SUMS"), os.path.join(here, name)
        require(os.path.isfile(sums) and os.path.isfile(file), "the documented commands left no %s and SHA256SUMS" % name)
        require(sha256_file(sums) == self.manifest, "SHA256SUMS downloads as another file than the kept one")
        digest = collect.read_manifest(read_text(sums), self.tag)[name]
        require(sha256_file(file) == digest, "%s downloads as another file than the kept checksums say" % name)
        tree = os.path.join(self.scratch, "trusted")
        archive.unpack(file, tree)
        for place in (verify.PROGRAM, verify.LAUNCHER):
            verify.check_program(tree, place, self.target)
        self.trusted = contents(tree)
        return digest

    def mise(self, name, command, env):
        """One documented mise command in fresh state: where, when it was started, its exit status and what it said.
        Waits once when GitHub limits questions without a login."""
        for attempt in (1, 2):
            home = self.fresh("%s %d" % (name, attempt))
            started = datetime.datetime.now(UTC)
            status, output = shell(command, home, self.tools + ":/usr/bin:/bin", env, os.path.join(home, "here"))
            self.say("%s, attempt %d: %s: exit status %d" % (name, attempt, " ".join(["%s=%s" % kv for kv in env.items()] + [command.strip()]), status), output)
            if status == 0 or attempt == 2 or not re.search(r"rate limit", output, re.I):
                return home, started, status, output
            wait = self.limit_ends()
            self.say("GitHub's limit for questions without a login; waiting %d s" % wait, "")
            time.sleep(wait)

    def limit_ends(self):
        _status, _headers, body = github.GitHub(self.repo, None).request("GET", "https://api.github.com/rate_limit", token=False)
        try:
            wait = int(json.loads(body)["resources"]["core"]["reset"] - time.time()) + 5
        except (ValueError, KeyError, TypeError):
            raise Refused("GitHub limits questions without a login and does not say until when")
        require(wait <= LIMIT_WAIT, "GitHub limits questions without a login for another %d s" % wait)
        return max(wait, 1)

    def ask(self, home, *question):
        """A question to mise in the state that a command left: (exit status, what it said, its complaints)."""
        env = {"HOME": home, "PATH": self.tools + ":/usr/bin:/bin", "NO_COLOR": "1"}
        p = subprocess.run([os.path.join(self.tools, "mise"), *question], env=env, cwd=os.path.join(home, "here"), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")

    def answered(self, home, *question):
        status, said, wrong = self.ask(home, *question)
        require(status == 0, "mise %s ended with status %d: %s%s" % (" ".join(question), status, said[-600:], wrong[-600:]))
        return said

    def age_limit(self, home):
        """(mise's age limit, where it was read). A value that it reports counts; it reports none when nothing is set."""
        status, said, wrong = self.ask(home, "settings", "get", "minimum_release_age")
        if status == 0:
            return span(said.strip().strip('"')), "mise settings get minimum_release_age"
        require("is not set" in wrong, "mise does not say what its age limit is: %s%s" % (said[-300:], wrong[-300:]))
        return span(pins.MISE_AGE_LIMIT), "the default of mise %s, from its settings.toml" % pins.MISE_VERSION

    def chosen(self, home):
        """(version, directory) of the one thing that mise installed. Nothing of it has run."""
        listed = self.answered(home, "ls", "--json")
        try:
            (tool, versions), = json.loads(listed).items()
            one, = versions
            place, version, there = one["install_path"], one["version"], one["installed"]
        except (ValueError, KeyError, TypeError, AttributeError):
            raise Refused("mise lists something else than one tool in one version: %r" % listed[-600:])
        require(tool.split("[")[0] == "github:" + self.repo, "mise installed %s" % tool)
        require(there is True and isinstance(version, str), "mise lists %r and did not install it" % (version,))
        return version, place

    def installed_by_mise(self, home, name):
        """What mise says that it installed is compared with the trusted archive before any of it runs."""
        version, place = self.chosen(home)
        require(version == self.version, "mise chose the release %s, not %s" % (version, self.version))
        installed = os.path.realpath(place)
        require(installed.startswith(os.path.realpath(home) + os.sep), "mise installed outside of its own directory: %s" % installed)
        self.compare(installed, name)
        which = self.answered(home, "which", "nokori").strip()
        require(which and os.path.realpath(which) == os.path.join(installed, verify.LAUNCHER), "mise finds nokori at %r" % which)
        self.works(which, home)
        self.try_out(installed, name)

    def pinned(self):
        command = self.one_command(documented.PINNED)
        require(command.strip().endswith("@" + self.version), "the guide at this commit is not for %s: %s" % (self.version, command))
        home, _started, status, output = self.mise("mise pinned", command, {})
        require(status == 0, "mise failed:\n%s" % output[-1500:])
        self.installed_by_mise(home, "mise pinned")
        return {"state": "passed", "command": command}

    def judged(self, home, started, status, output):
        """The route as far as mise's choice decides it. Only this release is compared and run."""
        limit, source = self.age_limit(home)
        seen = {"chosen": self.chosen(home)[0]} if status == 0 else dict(zip(("hidden", "named"), refusal(output, self.repo)))
        state, reason, ends = unpinned_state(self.version, self.release["published_at"], limit, started, **seen)
        route = {"state": state, "reason": reason, "asked at": stamp(started), "limit": "%d s" % limit.total_seconds(), "limit from": source}
        if "chosen" in seen:
            route["chosen"] = seen["chosen"]
        if ends:
            route["until"] = stamp(ends)
        return route

    def unpinned(self, waive):
        command = self.one_command(documented.UNPINNED)
        require("@" not in command, "the README's command names a version: %s" % command)
        home, *answer = self.mise("mise unpinned", command, {})
        route = dict(self.judged(home, *answer), command=command)
        if route["state"] == "passed":
            self.installed_by_mise(home, "mise unpinned")
        if route["state"] != "pending" or not waive:
            if route["state"] == "pending":
                route["then"] = "run this verification again after that time, without a waiver"
            return route
        key, value = WAIVED.split("=")
        self.waived = True  # from here on, whatever comes of it
        home, _started, status, output = self.mise("mise unpinned, NOT AS WRITTEN", command, {key: value})
        require(status == 0, "mise failed:\n%s" % output[-1500:])
        self.installed_by_mise(home, "mise unpinned waived")
        return {"state": "passed, not as written", "command": command, "waived with": WAIVED, "as written from": route["until"], "as written": route}


def started_on(env):
    """The ref and the commit that GitHub started this run on. For an annotated tag that is the tagged commit."""
    return {"ref": env.get("GITHUB_REF", ""), "sha": env.get("GITHUB_SHA", "")}


def install(a, evidence):
    require(not a.waive_age or a.repo != documented.REPOSITORY, "the age limit is not waived for %s" % documented.REPOSITORY)
    require(not [k for k in os.environ if re.search(r"TOKEN|SECRET|PASSWORD", k) and os.environ[k]], "the environment has a token; public files are fetched without one")
    release = json.loads(read_text(a.state_of_release))
    require((release.get("tag"), release.get("commit")) == (a.tag, a.commit) and release["digests"]["SHA256SUMS"] == a.manifest, "%s is about another release" % a.state_of_release)
    package.check_source(a.source, a.commit)
    package.check_source(CHECKOUT, a.tooling_sha)
    target = host_target()
    mise = os.path.join(a.tools, "mise")
    fetch(pins.MISE[target][:1], pins.MISE[target][1], mise, os.path.join(evidence, "acquisitions.jsonl"))
    os.chmod(mise, 0o755)
    log = open(os.path.join(evidence, "commands.txt"), "w", encoding="utf-8")

    def say(what, text):
        log.write("== %s\n%s\n" % (what, text.rstrip()))
        log.flush()
    scratch = os.path.realpath(tempfile.mkdtemp(prefix="nokori-published-", dir=os.environ.get("RUNNER_TEMP")))
    routes, i = {}, None
    result = {"repository": a.repo, "tag": a.tag, "commit": a.commit, "manifest_sha256": a.manifest, "published_at": release["published_at"], "target": target, "mise": pins.MISE_VERSION,
              "tooling_sha": a.tooling_sha, "started on": started_on(os.environ),
              "settings": "none of the client's settings changed", "routes": routes}
    try:
        runtime.fetch_images(target, os.path.join(evidence, "images.jsonl"))
        i = Install(a, scratch, release, say)
        routes["by hand"] = i.by_hand()
        routes["mise, fixed version"] = i.pinned()
        routes["mise, no version"] = i.unpinned(a.waive_age)
        result["verdict"] = verdict(routes)
    except Refused as e:
        result.update(verdict="failed", failure=str(e))
        raise
    finally:
        if i and i.waived:
            # Used, and not merely allowed: mise may have needed no waiver.
            result["settings"] = "%s for one command: %s" % (WAIVED, routes.get("mise, no version", {"state": "failed"})["state"])
        log.close()
        write_json(os.path.join(evidence, "public.json"), result)
        shutil.rmtree(scratch, ignore_errors=True)
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("look", "install"))
    for name in ("repo", "tag", "commit", "manifest"):
        ap.add_argument("--" + name, required=True)
    for name in ("out", "state-of-release", "source", "tooling-sha", "tools", "evidence"):
        ap.add_argument("--" + name)
    ap.add_argument("--waive-age", action="store_true")
    a = ap.parse_args()
    try:
        require(re.fullmatch(r"[0-9a-f]{40}", a.commit) and re.fullmatch(r"[0-9a-f]{64}", a.manifest), "a full commit and the checksum of SHA256SUMS are needed")
        if a.what == "look":
            write_json(a.out, look(github.GitHub(a.repo, os.environ.get("GH_TOKEN")), a.tag, a.commit, a.manifest))
            print(read_text(a.out))
            return
        require(a.state_of_release and a.source and a.tooling_sha and a.tools and a.evidence, "install needs --state-of-release, --source, --tooling-sha, --tools and --evidence")
        os.makedirs(a.evidence, exist_ok=True)
        result = install(a, a.evidence)
        print(json.dumps(result, indent=2))
        print("VERDICT: %s" % result["verdict"].upper())
    except Refused as e:
        if a.evidence:
            write_text(os.path.join(a.evidence, "failure.txt"), "%s\n" % e)
        sys.exit("published: %s" % e)


if __name__ == "__main__":
    main()
