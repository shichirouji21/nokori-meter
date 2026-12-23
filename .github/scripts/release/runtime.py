"""Runs an unpacked archive as a user would, away from its build, with made-up accounts and without a network.

Every run has an environment made from nothing. No run can reach a network, a login or the macOS Keychain:
  network    macOS: the sandbox denies it; Linux: containers without one. Each place shows that it holds.
  Keychain   CLAUDE_SECURESTORAGE_CONFIG_DIR is set and empty, with which nokori names no item
  programs   PATH has the stand-ins of a test and nothing else

On Linux the archive runs in the images of IMAGES, none of which has anything of the build."""

import json
import os
import re
import shutil
import subprocess
import sys

import verify
from common import Refused, acquire_by, require, run, write_text

OFFLINE = "(version 1)(allow default)(deny network*)"
# For the tests that talk to a server of their own on this machine.
LOOPBACK = OFFLINE + '(allow network-bind network-inbound (local ip "localhost:*"))(allow network-outbound (remote ip "localhost:*"))'
# A current system with musl, and two old ones with glibc 2.28 and 2.23, by digest.
IMAGES = {
    "alpine-3.23": "docker.io/library/alpine:3.23@sha256:469c9ea410b9215eaee7976ba6c0639039b444be8e5d638f7abbada189971eb2",
    "debian-10": "docker.io/library/debian:10@sha256:58ce6f1271ae1c8a2006ff7d3e54e9874d839f573d8009c20154ad0f2fb0a225",
    "ubuntu-16.04": "docker.io/library/ubuntu:16.04@sha256:1f1a2d56de1d604801a9671f301190704c25d604a416f59e03c04f5c6ffee0d6",
}


class Place:
    """Somewhere to run a command: this Mac without a network, or a container without one. The container is known by
    the id that Docker gave it, and it is gone when the place is left, also when entering it failed."""

    def __init__(self, name, image, shared, readable=None, rule=OFFLINE):
        self.name, self.image, self.shared, self.readable, self.rule, self.container = name, image, shared, readable, rule, None

    def __enter__(self):
        if self.image:
            mounts = ["-v", "%s:%s" % (self.shared, self.shared)]
            if self.readable:
                mounts += ["-v", "%s:%s:ro" % (self.readable, self.readable)]
            made = run(["docker", "create", "--init", "--network", "none", "--user", "%d:%d" % (os.getuid(), os.getgid())] + mounts + [self.image, "sleep", "1800"]).strip()
            require(re.fullmatch(r"[0-9a-f]{64}", made), "docker names no container: %r" % made)
            self.container = made
        try:
            if self.image:
                run(["docker", "start", self.container])
            self.no_network()
        except BaseException:
            self.leave(failed=True)
            raise
        return self

    def __exit__(self, kind, _value, _trace):
        self.leave(failed=kind is not None)

    def leave(self, failed):
        if self.container:
            p = subprocess.run(["docker", "rm", "--force", self.container], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            left, self.container = self.container, None
            if p.returncode != 0:
                said = "the container %s could not be removed: %s" % (left, p.stdout.decode("utf-8", "replace").strip())
                if not failed:
                    raise Refused(said)
                print(said, file=sys.stderr)  # the failure that came first is the one to report

    def command(self, env, argv, cwd):
        # Never through a search: the PATH of a test is part of the test.
        clean = ["/usr/bin/env", "-i"] + ["%s=%s" % kv for kv in sorted(env.items())] + list(argv)
        if self.image:
            return ["docker", "exec", "-w", cwd, self.container] + clean
        return ["/usr/bin/sandbox-exec", "-p", self.rule] + clean

    def run(self, env, argv, cwd=None, timeout=60):
        cwd = cwd or self.shared
        p = subprocess.run(self.command(env, argv, cwd), cwd=None if self.image else cwd, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")

    def no_network(self):
        if self.image:
            code, out, err = self.run({}, ["/bin/ls", "/sys/class/net"])
            require(code == 0 and out.split() == ["lo"], "the container %s has a network, or does not say: %r" % (self.name, (code, out, err)))
        else:
            # An address that is reserved for documentation: with the sandbox nothing may even ask for it.
            probe = "import socket\ntry: socket.create_connection(('192.0.2.1', 9), 5)\nexcept PermissionError: print('denied')\nexcept OSError as e: print(e)"
            code, out, err = self.run({"PATH": "/usr/bin:/bin"}, [sys.executable, "-I", "-c", probe])
            require(code == 0 and out.strip() == "denied", "the sandbox does not deny the network: %r" % ((code, out, err),))


def fetch_images(target, ledger):
    for _name, image in places(target):
        if image:
            acquire_by(["docker", "pull", "--quiet", image], ledger)


def places(target):
    return [("macos", None)] if target.startswith("macos-") else sorted(IMAGES.items())


# ------------------------------------------------------------------ a scene

BILLING = """[providers.codex]
enabled = false
[providers.copilot]
enabled = false
[providers.claude]
mode = "enterprise"
five_hour = false
weekly = false
fable_weekly = false
other_weekly = false
[providers.claude.billing]
admin_key_env = "MADE_UP_KEY"
user_id = "user_01MadeUp"
"""
CLAUDE_ONLY = "[providers.codex]\nenabled = false\n[providers.copilot]\nenabled = false\n"
IDENTITY = {"oauthAccount": {"accountUuid": "MADE-UP-ACCOUNT", "organizationUuid": "MADE-UP-ORG", "emailAddress": "alice@example.com", "organizationType": "claude_max"}}
LOGIN = {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty", "email": "alice@example.com", "orgId": "MADE-UP-ORG", "subscriptionType": "max"}
CREDENTIAL = {"claudeAiOauth": {"accessToken": "MADE-UP-TOKEN", "refreshToken": "MADE-UP-REFRESH", "expiresAt": 4102444800000, "subscriptionType": "max"}}
SECRETS = ("MADE-UP-TOKEN", "MADE-UP-REFRESH", "sk-ant-api01-made-up", "alice@example.com", "MADE-UP-ACCOUNT", "MADE-UP-ORG")


class Scene:
    def __init__(self, base, name, config="", login=None):
        self.dir = os.path.join(base, name)
        self.home, self.bin = os.path.join(self.dir, "home"), os.path.join(self.dir, "bin")
        for d in (self.home, self.bin, os.path.join(self.home, "claude")):
            os.makedirs(d)
        write_text(os.path.join(self.home, ".config/nokori-meter/config.toml"), config)
        if login is not None:
            write_text(os.path.join(self.home, "claude/.claude.json"), json.dumps(IDENTITY))
            write_text(os.path.join(self.home, "claude/.credentials.json"), json.dumps(CREDENTIAL))
            os.chmod(os.path.join(self.home, "claude/.credentials.json"), 0o600)
            stub = os.path.join(self.bin, "claude")
            write_text(stub, "#!/bin/sh\n[ \"$*\" = 'auth status --json' ] || exit 9\necho \"$*\" >> '%s/claude.calls'\necho '%s'\n" % (self.dir, json.dumps(login)))
            os.chmod(stub, 0o755)
        self.env = {"HOME": self.home, "XDG_CACHE_HOME": os.path.join(self.dir, "cache"), "PATH": self.bin, "LC_ALL": "C", "TERM": "dumb", "TZ": "UTC",
                    "CLAUDE_CONFIG_DIR": os.path.join(self.home, "claude"), "CLAUDE_SECURESTORAGE_CONFIG_DIR": "",
                    "CODEX_HOME": os.path.join(self.home, "codex"), "GH_CONFIG_DIR": os.path.join(self.home, "gh")}


def reason(answer, provider="claude"):
    """The reason code of a provider that failed, from a whole JSON answer; anything else is a refusal."""
    code, out, err = answer
    require(code == 1, "exit status %d, 1 expected: %s%s" % (code, out[-300:], err[-300:]))
    try:
        found = json.loads(out)
        require(found["schema_version"] == 2, "schema_version %r" % found["schema_version"])
        return found["providers"][provider]["reason"]["code"]
    except (ValueError, KeyError, TypeError) as e:
        raise Refused("no reason code in the answer (%s): %s%s" % (e, out[-300:], err[-300:]))


# What has to run in every place, by name. A receipt lists what ran, and collect.py compares it with this.
COMMANDS = ("--version", "through an absolute link", "through a chain of links", "through a relative link", "through a link to its directory", "by PATH, through a link",
            "by PATH, in bin", "by a relative path", "without a PATH", "--help", "a wrong option", "a wrong configuration")
TRUST = ("the archive's certificates", "both variables empty", "SSL_CERT_FILE unusable", "SSL_CERT_FILE missing", "NOKORI_CA_BUNDLE unusable", "SSL_CERT_FILE unusable, NOKORI_CA_BUNDLE good",
         "SSL_CERT_FILE good, NOKORI_CA_BUNDLE unusable", "the archive's certificates broken", "the archive's certificates broken, SSL_CERT_FILE good",
         "the archive's certificates broken, NOKORI_CA_BUNDLE good", "the archive's certificates missing")
CLAUDE = ("signed out", "signed in")
LAUNCHER = ("NOKORI_CA_BUNDLE unset", "NOKORI_CA_BUNDLE empty", "NOKORI_CA_BUNDLE set", "ended by a signal", "without its program")
RELINKED = ("the changed GMP runs", "the shipped program has none of it")
EXECUTABLE = "nokori.executable."


def all_of(done, wanted):
    require(tuple(done) == wanted, "not every check ran: %s" % ", ".join(sorted(set(wanted) ^ set(done)) or ["another order"]))
    return list(done)


def expect(what, got, wanted):
    require(got == wanted, "%s: %r, expected %r" % (what, got, wanted))


# ------------------------------------------------------------------ the checks of one place

def check_commands(place, base, tree, version):
    """Version, help, wrong arguments and configuration, by every way to name the command."""
    nokori = os.path.join(tree, verify.LAUNCHER)
    s = Scene(base, "commands")
    line = (0, "nokori %s\n" % version, "")
    links = os.path.join(s.dir, "links")
    os.makedirs(links)
    os.symlink(nokori, os.path.join(links, "absolute"))
    os.symlink("absolute", os.path.join(links, "chain"))
    os.symlink(os.path.relpath(nokori, links), os.path.join(links, "relative"))
    os.symlink(os.path.join(tree, "bin"), os.path.join(links, "directory"))
    os.symlink(nokori, os.path.join(s.bin, "nokori"))
    done = []

    def case(name, got, wanted):
        expect(name, got, wanted)
        done.append(name)
    version_by = lambda argv, env=s.env, **more: place.run(env, argv + ["--version"], **more)
    case("--version", version_by([nokori]), line)
    for name, link in (("through an absolute link", "absolute"), ("through a chain of links", "chain"), ("through a relative link", "relative"), ("through a link to its directory", "directory/nokori")):
        case(name, version_by([os.path.join(links, link)]), line)
    case("by PATH, through a link", version_by(["nokori"]), line)
    case("by PATH, in bin", version_by(["nokori"], dict(s.env, PATH=os.path.join(tree, "bin"))), line)
    case("by a relative path", version_by(["bin/nokori"], cwd=tree), line)
    case("without a PATH", version_by([nokori], {k: v for k, v in s.env.items() if k != "PATH"}), line)
    code, out, err = place.run(s.env, [nokori, "--help"])
    case("--help", (code, out[:23], err), (0, "Usage: nokori [OPTIONS]", ""))
    case("a wrong option", place.run(s.env, [nokori, "--bogus"]), (2, "", "nokori: unknown option --bogus\nTry 'nokori --help'.\n"))
    bad = Scene(base, "bad-config", "[providers.claude]\nmode = \"team\"\n")
    code, out, err = place.run(bad.env, [nokori])
    case("a wrong configuration", (code, out, "config.toml:2:8: providers.claude.mode" in err), (2, "", True))
    return all_of(done, COMMANDS)


def check_trust(place, base, tree):
    """Which certificates the program takes, shown by what it says when it cannot connect: with usable ones
    network_error, since there is no network; without, tls_trust_unavailable, before any connection."""
    s = Scene(base, "trust", BILLING)
    env = dict(s.env, MADE_UP_KEY="sk-ant-api01-made-up")
    bundle = os.path.join(tree, verify.BUNDLE)
    good, bad = os.path.join(s.dir, "good.crt"), os.path.join(s.dir, "bad.crt")
    shutil.copy(bundle, good)
    write_text(bad, "no certificate\n")
    works, fails = "network_error", "tls_trust_unavailable"
    nokori, done = os.path.join(tree, verify.LAUNCHER), []

    def case(what, wanted, **more):
        answer = place.run(dict(env, **more), [nokori, "--json", "--no-cache"])
        expect(what, reason(answer), wanted)
        require(not any(x in answer[1] + answer[2] for x in SECRETS), "%s: the answer has a secret" % what)
        done.append(what)

    case("the archive's certificates", works)
    case("both variables empty", works, SSL_CERT_FILE="", NOKORI_CA_BUNDLE="")
    case("SSL_CERT_FILE unusable", fails, SSL_CERT_FILE=bad)
    case("SSL_CERT_FILE missing", fails, SSL_CERT_FILE=bad + ".none")
    case("NOKORI_CA_BUNDLE unusable", fails, NOKORI_CA_BUNDLE=bad)
    case("SSL_CERT_FILE unusable, NOKORI_CA_BUNDLE good", fails, SSL_CERT_FILE=bad, NOKORI_CA_BUNDLE=good)
    case("SSL_CERT_FILE good, NOKORI_CA_BUNDLE unusable", works, SSL_CERT_FILE=good, NOKORI_CA_BUNDLE=bad)
    held = open(bundle, "rb").read()
    try:
        write_text(bundle, "no certificate\n")
        case("the archive's certificates broken", fails)
        case("the archive's certificates broken, SSL_CERT_FILE good", works, SSL_CERT_FILE=good)
        case("the archive's certificates broken, NOKORI_CA_BUNDLE good", works, NOKORI_CA_BUNDLE=good)
        os.remove(bundle)
        case("the archive's certificates missing", fails)
    finally:
        with open(bundle, "wb") as f:
            f.write(held)
    return all_of(done, TRUST)


def check_claude(place, base, tree, target):
    """The login of Claude Code, with a stand-in for `claude`. On macOS nothing gets as far as the credential."""
    nokori = os.path.join(tree, verify.LAUNCHER)
    cases = [("signed out", {"loggedIn": False, "authMethod": "none"}, "not_logged_in"),
             ("signed in", LOGIN, "credential_unavailable" if target.startswith("macos-") else "network_error")]
    for name, login, wanted in cases:
        s = Scene(base, "claude-" + name.replace(" ", "-"), CLAUDE_ONLY, login)
        answer = place.run(s.env, [nokori, "--json", "--debug", "--no-cache"])
        expect("Claude, %s" % name, reason(answer), wanted)
        require(not any(x in answer[1] + answer[2] for x in SECRETS), "Claude, %s: the answer has a secret" % name)
        with open(os.path.join(s.dir, "claude.calls"), encoding="utf-8") as f:
            expect("Claude, %s: what was asked of claude" % name, f.read(), "auth status --json\n")
    return all_of([c[0] for c in cases], CLAUDE)


def check_suite(place, base, tree, suite, checkout, pattern):
    """The tests of this repository, with the archive's command as the program under test. The locale is for the
    test program, which reads and passes on UTF-8; it starts nokori itself under LC_ALL=C."""
    s = Scene(base, "suite")
    env = {"HOME": s.home, "TMPDIR": s.dir, "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8" if place.image else "en_US.UTF-8", "CLAUDE_SECURESTORAGE_CONFIG_DIR": "", "NOKORI_EXE": os.path.join(tree, verify.LAUNCHER)}
    chosen = ["--pattern", pattern] if pattern else []
    code, out, err = place.run(env, [suite, "--list-tests"] + chosen, cwd=checkout)
    names = out.splitlines()
    require(code == 0 and len(names) >= 30, "the test program lists %d tests: %s" % (len(names), err[-300:]))
    code, out, err = place.run(env, [suite, "--color=never"] + chosen, cwd=checkout, timeout=600)
    require(code == 0 and re.search(r"^All %d tests passed" % len(names), out, re.M), "the test suite failed in %s:\n%s%s" % (place.name, out[-3000:], err[-1000:]))
    require(not re.search(r"\bSKIP", out), "the test suite skipped a test")
    require(len(set(names)) == len(names) and (not pattern or all(n.startswith(EXECUTABLE) for n in names)), "the test program lists other tests than were asked for")
    return names


# ------------------------------------------------------------------ the launcher itself

RECORDER = """#!/bin/sh
{ echo "pid $$"; echo "cwd $(pwd)"; for a in "$@"; do printf 'arg <%s>\\n' "$a"; done; /usr/bin/env; } > "$RECORD"
[ "$1" != end-by-signal ] || kill -TERM $$
exit 7
"""


def check_launcher(base, tree):
    """What the launcher hands on, seen by a recorder in the program's place, in a copy. nokori does not run here."""
    copy = os.path.join(base, "recorded: tree")
    shutil.copytree(tree, copy)
    program = os.path.join(copy, verify.PROGRAM)
    write_text(program, RECORDER)
    os.chmod(program, 0o755)
    launcher, record = os.path.join(copy, verify.LAUNCHER), os.path.join(base, "record")
    bundle = os.path.join(os.path.realpath(copy), verify.BUNDLE)

    def start(arguments, **more):
        env = dict({"RECORD": record, "PATH": "/made/up:/usr/bin:/bin", "A_VARIABLE": "a b"}, **more)
        p = subprocess.Popen([launcher] + arguments, env=env, cwd="/", stdin=subprocess.DEVNULL)
        status = p.wait(30)
        with open(record, encoding="utf-8") as f:
            lines = f.read().splitlines()
        os.remove(record)
        got = dict(l.split("=", 1) for l in lines if re.match(r"\w+=", l))
        require("pid %d" % p.pid in lines, "the launcher does not become the program")
        require("cwd /" in lines, "the launcher changes the working directory")
        expect("the arguments", [l[5:-1] for l in lines if l.startswith("arg <")], arguments)
        ours = {k: v for k, v in got.items() if k not in ("PWD", "OLDPWD", "SHLVL", "_")}
        expect("the other variables", {k: v for k, v in ours.items() if k != "NOKORI_CA_BUNDLE"}, {k: v for k, v in env.items() if k != "NOKORI_CA_BUNDLE"})
        return status, got.get("NOKORI_CA_BUNDLE")

    # In the order of LAUNCHER.
    expect("without NOKORI_CA_BUNDLE", start(["a b", "", "--x=*", "caf\u00e9"]), (7, bundle))
    expect("with NOKORI_CA_BUNDLE empty", start([], NOKORI_CA_BUNDLE=""), (7, bundle))
    expect("with NOKORI_CA_BUNDLE set", start([], NOKORI_CA_BUNDLE="/mine"), (7, "/mine"))
    expect("a program ended by a signal", start(["end-by-signal"]), (-15, bundle))
    os.remove(program)
    p = subprocess.run([launcher], env={}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    require(p.returncode == 127 and b"the files of the archive belong together" in p.stderr, "a launcher without its program: %r" % p)
    shutil.rmtree(copy)
    return list(LAUNCHER)


def check_all(tree, target, version, scratch, suite, checkout):
    """Every check, with the tree moved to a directory with an unusual name. Returns the names of what ran."""
    moved = os.path.join(scratch, "moved to caf\u00e9 a b")
    shutil.copytree(tree, moved)
    inside = os.path.join(scratch, "nokori-test")
    shutil.copy(suite, inside)
    results = {"launcher": check_launcher(scratch, moved)}
    for name, image in places(target):
        base = os.path.join(scratch, name)
        os.makedirs(base)
        with Place(name, image, scratch, checkout) as place:
            results[name] = {"commands": check_commands(place, base, moved, version), "trust": check_trust(place, base, moved),
                             "claude": check_claude(place, base, moved, target), "suite": check_suite(place, base, moved, inside, checkout, "/executable/")}
    return results
