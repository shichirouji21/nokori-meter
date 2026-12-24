"""Builds the program and the launcher of a portable archive, natively, from checked inputs only.

  python3 build.py acquire --downloads DIR [--target TARGET]
      fetches what DIR does not hold yet, each file against its pin; the only step that uses the network
  python3 build.py build   --downloads DIR --source SOURCE.tar.gz --out OUT [--work WORK] [--gmp GMP.tar.xz]
                           [--no-network] [--relink GMP.tar.xz]
      builds from DIR and the source archive; WORK must not exist and holds everything built on the way;
      --no-network refuses to start where the network can be reached; --relink links the program a second time,
      with that GMP, into OUT/relinked

On Linux this runs in Alpine (see package.py), as the program is linked against Alpine's C library, statically.
WORK has a fixed place by default: two of its paths end up in the program, so another place gives other bytes.

OUT receives nokori, launcher, nokori-test, the linker maps, cabal's plan, the licences that come with GHC and
build-info.json."""

import argparse
import glob
import json
import os
import re
import shutil
import socket
import sys

import branches
import lock
import pins
from common import COMMAND, PRODUCT, Refused, fetch, host_target, read_text, require, run, sha256_file, write_json, write_text

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = {"macos": "/private/tmp/nokori-meter-build", "linux": "/build"}
# The objects of GHC's library ghc-bignum itself. On macOS its archive holds all of GMP besides.
BIGNUM_OWN = {n + ".o" for n in "Backend BigNat GMP Integer Native Natural Primitives Selected WordArray gmp_wrappers".split()}
TRIPLE = {"macos-arm64": "aarch64-apple-darwin", "macos-x64": "x86_64-apple-darwin",
          "linux-arm64": "aarch64-unknown-linux-musl", "linux-x64": "x86_64-unknown-linux-musl"}
IDENTIFIER = "io.github.shichirouji21.nokori-meter"
# In WORK: whose it is, so that nobody removes the directory of another build.
OWNER = "owner"


def asset(pin):
    return pin[0].rsplit("/", 1)[1]


# ------------------------------------------------------------------ inputs

def inputs(target, packages):
    """Every pinned file a build of this target reads: (path in the downloads, addresses, SHA-256)."""
    files = [(asset(pins.GHC[target]), pins.GHC[target][:1], pins.GHC[target][1]),
             (asset(pins.CABAL[target]), pins.CABAL[target][:1], pins.CABAL[target][1]),
             (pins.GMP_SOURCE, pins.GMP_URLS, pins.GMP_SHA256),
             ("ca-bundle.crt", pins.CA_URLS, pins.CA_SHA256)]
    for p in packages:
        source, metadata = pins.hackage_urls(p.name, p.version, p.revision)
        files.append(("packages/%s-%s.tar.gz" % (p.name, p.version), source, p.source))
        files.append(("packages/%s-%s.cabal" % (p.name, p.version), metadata, p.metadata))
    return files


def acquire(target, downloads):
    os.makedirs(downloads, exist_ok=True)
    for path, urls, sha256 in inputs(target, lock.read_lock()):
        fetch(urls, sha256, os.path.join(downloads, path), os.path.join(downloads, "acquisitions.jsonl"))


def check_inputs(target, downloads, packages):
    wrong = []
    for path, _urls, sha256 in inputs(target, packages):
        file = os.path.join(downloads, path)
        if not os.path.isfile(file) or sha256_file(file) != sha256:
            wrong.append(path)
    require(not wrong, "not in the downloads with the pinned content: %s" % ", ".join(wrong[:5]))
    extra = set(os.listdir(os.path.join(downloads, "packages"))) - {p.split("/")[1] for p, _u, _s in inputs(target, packages) if "/" in p}
    require(not extra, "the package directory holds more than the lock: %s" % ", ".join(sorted(extra)[:5]))


# ------------------------------------------------------------------ steps

class Build:
    def __init__(self, target, downloads, work):
        self.target, self.downloads, self.work = target, os.path.abspath(downloads), work
        self.macos = target.startswith("macos-")
        # Apple's linker may lose the offset of a branch of one byte, which only this target has (branches.py).
        self.intel_mac = target == "macos-x64"
        self.log = os.path.join(work, "build.log")
        self.gmp = os.path.join(work, "gmp")
        self.source = os.path.join(work, "source")
        self.env = {"HOME": os.path.join(work, "home"), "TMPDIR": os.path.join(work, "tmp"), "CABAL_DIR": os.path.join(work, "cabal"),
                    "LANG": "en_US.UTF-8" if self.macos else "C.UTF-8",
                    "PATH": ":".join([os.path.join(work, "ghc/bin"), os.path.join(work, "cabal-bin"), "/usr/bin", "/bin", "/usr/sbin", "/sbin"])}
        if self.macos:
            self.env["MACOSX_DEPLOYMENT_TARGET"] = pins.MACOS_MINIMUM

    def run(self, *argv, **kwargs):
        return run(list(argv), env=self.env, log=self.log, **kwargs)

    def unpack(self, archive, name):
        """The single top directory of a source archive, in WORK/unpacked/NAME."""
        into = os.path.join(self.work, "unpacked", name)
        os.makedirs(into)
        self.run("tar", "-xf", archive, "-C", into)
        top = os.listdir(into)
        require(len(top) == 1, "%s has %d top entries" % (os.path.basename(archive), len(top)))
        return os.path.join(into, top[0])

    def compiler(self, out):
        tree = self.unpack(os.path.join(self.downloads, asset(pins.GHC[self.target])), "ghc")
        for text in glob.glob(os.path.join(tree, "share/doc/*/*/LICENSE")):
            package = os.path.basename(os.path.dirname(text))
            os.makedirs(os.path.join(out, "ghc-licences"), exist_ok=True)
            shutil.copy(text, os.path.join(out, "ghc-licences", package))
        shutil.rmtree(os.path.join(tree, "doc"), ignore_errors=True)
        self.run("./configure", "--prefix=" + os.path.join(self.work, "ghc"), cwd=tree)
        self.run("make", "install", cwd=tree)
        os.makedirs(os.path.join(self.work, "cabal-bin"))
        self.run("tar", "-xf", os.path.join(self.downloads, asset(pins.CABAL[self.target])), "-C", os.path.join(self.work, "cabal-bin"))
        require(self.run("ghc", "--numeric-version").strip() == pins.GHC_VERSION, "another GHC answers")
        require(self.run("cabal", "--numeric-version").strip() == pins.CABAL_VERSION, "another cabal answers")
        self.without_embedded_gmp()

    def without_embedded_gmp(self):
        """Leaves GHC's own objects alone in the archive of ghc-bignum. GHC's macOS distribution has GMP in it,
        and the linker would take that one whatever GMP it is given."""
        found = [f for f in glob.glob(os.path.join(self.work, "ghc/lib/**/libHSghc-bignum-*.a"), recursive=True)
                 if re.search(r"/libHSghc-bignum-[0-9.]+-[0-9a-f]+\.a$", f)]
        require(len(found) == 1, "%d archives of ghc-bignum" % len(found))
        members = lambda: [m for m in self.run("ar", "t", found[0]).splitlines() if m and not m.startswith("__.SYMDEF")]
        before = members()
        require(BIGNUM_OWN <= set(before) and len(before) == len(set(before)), "ghc-bignum's archive is not the one that was read")
        foreign = [m for m in before if m not in BIGNUM_OWN]
        require(self.macos or not foreign, "ghc-bignum's archive holds more than its own objects")
        if foreign:
            self.run("ar", "d", found[0], *foreign)
            self.run("ranlib", found[0])
        require(set(members()) == BIGNUM_OWN, "GMP's objects are still in ghc-bignum's archive")

    def big_numbers(self, archive, name):
        """GMP for any CPU of the architecture, static, installed in WORK/gmp. For Intel Macs it is built from C alone,
        by its own option: its assembly has two branches that Apple's linker may link wrongly."""
        tree = self.unpack(archive, name)
        shutil.rmtree(self.gmp, ignore_errors=True)
        compiler = "/usr/bin/clang" if self.macos else "gcc"
        triple = TRIPLE[self.target]
        self.run("./configure", "--prefix=" + self.gmp, "--build=" + triple, "--host=" + triple, "--disable-shared", "--enable-static",
                 "--with-pic", "CC=%s -std=gnu17" % compiler, *(["--disable-assembly"] if self.intel_mac else []), cwd=tree)
        jobs = "-j%d" % (os.cpu_count() or 2)
        self.run("make", jobs, cwd=tree)
        self.run("make", jobs, "check", cwd=tree)
        self.run("make", "install", cwd=tree)

    def program(self, name, out, tests):
        """Plans, checks the plan against the lock, builds the program and, when asked, its test suite."""
        packages = lock.read_lock()
        maps, dist = os.path.join(self.work, "maps-" + name), os.path.join(self.work, "dist-" + name)
        os.makedirs(maps)
        write_text(os.path.join(self.env["CABAL_DIR"], "config"),
                   "repository locked\n  url: file+noindex://%s/packages\nremote-repo-cache: %s/cabal/packages\n" % (self.work, self.work))
        project = "%s-portable.project" % PRODUCT
        write_text(os.path.join(self.source, project), lock.project_file(packages, self.target, self.gmp, maps))
        cabal = ["cabal", "build", "--project-file=" + project, "--builddir=" + dist]
        plan = os.path.join(dist, "cache/plan.json")
        self.run(*cabal, "--dry-run", "all", cwd=self.source)
        with open(plan, encoding="utf-8") as f:
            lock.check_plan(json.load(f), packages)
        self.run(*cabal, "exe:nokori", cwd=self.source)
        link_map = os.path.join(maps, "link.map" if self.macos else COMMAND + ".map")
        shutil.copy(link_map, os.path.join(out, "nokori.map"))
        self.look_at_branches(link_map)
        if tests:
            self.run(*cabal, "all", cwd=self.source)
        with open(plan, encoding="utf-8") as f:
            built = json.load(f)
        lock.check_plan(built, packages)
        lock.check_program(built, packages, pins.GHC_LIBRARIES)
        shutil.copy(plan, os.path.join(out, "plan.json"))
        for component, file in (("exe:nokori", "nokori"), ("test:nokori-test", "nokori-test"))[:2 if tests else 1]:
            paths = [u["bin-file"] for u in built["install-plan"] if u.get("component-name") == component and u["pkg-name"] == PRODUCT]
            require(len(paths) == 1 and os.path.isfile(paths[0]), "cabal built no %s" % component)
            shutil.copy(paths[0], os.path.join(out, file))
        self.finish(os.path.join(out, "nokori"), "program")

    def launcher(self, out):
        file = os.path.join(out, "launcher")
        source = os.path.join(HERE, "launcher.c")
        flags = ["-std=gnu17", "-O2", "-Wall", "-Wextra", "-Werror", "-o", file, source]
        if self.intel_mac:
            # In two steps, so that the object is still there to be looked at; in tmp, where the inventory knows our objects.
            object_file = os.path.join(self.env["TMPDIR"], "launcher.o")
            self.run("/usr/bin/clang", *flags[:-3], "-c", "-o", object_file, source)
            self.run("/usr/bin/clang", "-o", file, object_file, "-Wl,-map,%s/launcher.map" % out)
            self.look_at_branches(os.path.join(out, "launcher.map"))
        elif self.macos:
            self.run("/usr/bin/clang", *flags, "-Wl,-map,%s/launcher.map" % out)
        else:
            self.run("gcc", "-static", *flags, "-Wl,-Map=%s/launcher.map" % out)
        self.finish(file, "launcher")

    def look_at_branches(self, link_map):
        """Ends the build when the linker was given a branch that it may link wrongly."""
        if not self.intel_mac:
            return
        with open(link_map, encoding="utf-8", errors="replace") as f:
            looked, files = branches.check(f.read())
        said = "%s: no branch of one byte in the %d objects of %d files that were linked" % (os.path.basename(link_map), looked, files)
        print(said)
        with open(self.log, "a", encoding="utf-8") as f:
            f.write(said + "\n")

    def finish(self, file, part):
        os.chmod(file, 0o755)
        self.run("strip", file)
        if self.macos:
            # Without a name of its own the signature takes the file's, and equal programs differ.
            self.run("codesign", "--force", "--sign", "-", "--identifier", "%s.%s" % (IDENTIFIER, part), file)
            self.run("codesign", "--verify", "--strict", file)

    def tools(self):
        """The versions of what built this, as the tools state them."""
        first = lambda *argv: self.run(*argv).splitlines()[0]
        found = {"ghc": first("ghc", "--version"), "cabal": first("cabal", "--version"), "c": first("/usr/bin/clang" if self.macos else "gcc", "--version")}
        if self.macos:
            found["macos"] = first("sw_vers", "-productVersion")
            found["sdk"] = first("xcrun", "--show-sdk-version")
        else:
            found["alpine"] = read_text("/etc/alpine-release").strip()
            installed = {}
            for line in read_text("/lib/apk/db/installed" if os.path.exists("/lib/apk/db/installed") else "/usr/lib/apk/db/installed").split("\n\n"):
                fields = dict(l.split(":", 1) for l in line.splitlines() if re.match(r"[PV]:", l))
                if fields:
                    installed[fields["P"]] = fields["V"]
            found["alpine-packages"] = installed
        return found


def check_tools(tools, target):
    """The record of what built an archive is whole, and the pinned tools are the pinned ones."""
    require(isinstance(tools, dict), "nothing says what built this")
    system = target.split("-")[0]
    names = {"ghc", "cabal", "c"} | ({"macos", "sdk"} if system == "macos" else {"alpine", "alpine-packages"})
    require(set(tools) == names and all(tools.values()), "the record of the tools is not whole: %s" % ", ".join(sorted(set(tools) ^ names) or sorted(k for k in names if not tools[k])))
    require(str(tools["ghc"]).endswith(" version " + pins.GHC_VERSION), "another GHC: %s" % tools["ghc"])
    require(str(tools["cabal"]).split()[:3] == ["cabal-install", "version", pins.CABAL_VERSION], "another cabal: %s" % tools["cabal"])
    if system == "linux":
        installed = tools["alpine-packages"]
        require(isinstance(installed, dict) and set(pins.ALPINE_PACKAGES) | set(pins.ALPINE_REVIEWED) <= set(installed), "the record of Alpine's packages is not whole")
        for package, upstream in pins.ALPINE_REVIEWED.items():
            require(re.fullmatch(re.escape(upstream) + r"-r\d+", installed[package]), "Alpine's %s is %s; the licence of %s was read" % (package, installed[package], upstream))


# ------------------------------------------------------------------ commands

def network_is_denied():
    try:
        socket.create_connection(("hackage.haskell.org", 443), 5).close()
        return False
    except OSError:
        return True


def build(target, downloads, source, out, work, gmp, no_network, again, owner):
    require(target == host_target(), "a build of %s was asked for on %s; every build is native" % (target, host_target()))
    require(not no_network or network_is_denied(), "the network can be reached; this build was to run without it")
    packages = lock.read_lock()
    check_inputs(target, downloads, packages)
    require(not os.path.exists(work), "%s exists; a build starts from nothing" % work)
    require(not os.listdir(out), "%s is not empty" % out)
    os.mkdir(work, 0o700)
    write_text(os.path.join(work, OWNER), owner)
    b = Build(target, downloads, work)
    try:
        steps(b, source, out, gmp, no_network, again)
    finally:
        if os.path.exists(b.log):
            shutil.copy(b.log, os.path.join(out, "build.log"))


def steps(b, source, out, gmp, no_network, again):
    for name in ("home", "tmp", "cabal", "source"):
        os.mkdir(os.path.join(b.work, name))
    shutil.copytree(os.path.join(b.downloads, "packages"), os.path.join(b.work, "packages"))
    b.run("tar", "-xf", source, "-C", b.source, "--strip-components=1")
    b.compiler(out)
    b.big_numbers(gmp or os.path.join(b.downloads, pins.GMP_SOURCE), "gmp")
    b.program("program", out, tests=True)
    b.launcher(out)
    write_json(os.path.join(out, "build-info.json"), {
        "target": b.target, "network_denied": network_is_denied() if no_network else None, "tools": b.tools(),
        "gmp_source_sha256": sha256_file(gmp or os.path.join(b.downloads, pins.GMP_SOURCE)), "source_archive_sha256": sha256_file(source),
        "sha256": {name: sha256_file(os.path.join(out, name)) for name in ("nokori", "launcher", "nokori-test")}})
    if again:
        os.mkdir(os.path.join(out, "relinked"))
        b.big_numbers(again, "gmp-again")
        b.program("again", os.path.join(out, "relinked"), tests=False)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("acquire", "build"))
    ap.add_argument("--downloads", required=True)
    ap.add_argument("--target", default=None)
    ap.add_argument("--source")
    ap.add_argument("--out")
    ap.add_argument("--work")
    ap.add_argument("--gmp")
    ap.add_argument("--relink")
    ap.add_argument("--owner", default="")
    ap.add_argument("--no-network", action="store_true")
    a = ap.parse_args()
    try:
        target = a.target or host_target()
        require(target in pins.GHC, "no such target: %s" % target)
        if a.command == "acquire":
            return acquire(target, a.downloads)
        require(a.out and a.source, "build needs --source and --out")
        os.makedirs(a.out, exist_ok=True)
        work = os.path.abspath(a.work) if a.work else WORK[target.split("-")[0]]
        whole = lambda path: path and os.path.abspath(path)
        build(target, a.downloads, whole(a.source), whole(a.out), work, whole(a.gmp), a.no_network, whole(a.relink), a.owner)
    except Refused as e:
        sys.exit("build: %s" % e)


if __name__ == "__main__":
    main()
