"""Builds one portable archive of a commit, natively, from its clean checkout.

  python3 package.py --source CHECKOUT --source-sha SHA --tooling-sha SHA --tag vX.Y.Z --state candidate|tagged
                     --downloads DIR --build DIR --dist DIR

The archive goes to --dist, what the checks need of the build (its test program, its plan, its maps) to --build.
Fetching comes first; the build itself runs without a network, on Linux in a container of the pinned Alpine image."""

import argparse
import gzip
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tarfile

import archive
import build
import inventory
import lock
import pins
from common import COMMAND, PRODUCT, Refused, acquire_by, host_target, read_text, require, run, sha256_file, write_json, write_text

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = ".github/scripts/release"
OFFLINE = "(version 1)(allow default)(deny network*)"

def asset_name(tag, target):
    return "%s-%s-%s.tar.gz" % (PRODUCT, tag, target)


def declared_version(checkout):
    found = re.findall(r"^version:[ \t]*(\S+)[ \t]*$", read_text(os.path.join(checkout, PRODUCT + ".cabal")), re.M)
    require(len(found) == 1 and re.fullmatch(r"\d+\.\d+\.\d+", found[0]), "the Cabal file declares no version X.Y.Z")
    return found[0]


def check_source(checkout, sha):
    require(re.fullmatch(r"[0-9a-f]{40}", sha), "not a full commit: %r" % sha)
    head = run(["git", "-C", checkout, "rev-parse", "HEAD"]).strip()
    require(head == sha, "the checkout is at %s, not %s" % (head, sha))
    changed = run(["git", "-C", checkout, "status", "--porcelain", "--untracked-files=all"])
    require(not changed, "the checkout is not clean:\n%s" % changed)


def git_archive(checkout, tree, prefix):
    p = subprocess.run(["git", "-C", checkout, "archive", "--format=tar", "--prefix=%s/" % prefix, tree], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    require(p.returncode == 0 and p.stdout, "git archive ended with status %d: %s" % (p.returncode, p.stderr.decode("utf-8", "replace")))
    return p.stdout


def write_gzip(data, path):
    with open(path, "xb") as raw, gzip.GzipFile("", "wb", 9, raw, 0) as z:
        z.write(data)


def export(checkout, commit, prefix, path):
    """The files of a commit, below PREFIX, as a .tar.gz with the same content each time."""
    write_gzip(git_archive(checkout, commit, prefix), path)


def export_scripts(tooling_sha, path):
    """The scripts as they are in the tooling commit, from the checkout that this file is in, below release/."""
    checkout = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
    plain = io.BytesIO()
    # git gives the files of a directory the present time.
    with tarfile.open(fileobj=io.BytesIO(git_archive(checkout, "%s:%s" % (tooling_sha, SCRIPTS), "release"))) as given, tarfile.open(fileobj=plain, mode="w", format=tarfile.USTAR_FORMAT) as same:
        for m in given:
            m.mtime = archive.TIME
            same.addfile(m, given.extractfile(m) if m.isreg() else None)
    write_gzip(plain.getvalue(), path)


MARKER = "nokori: this program has a changed GMP"
MARKER_ASKED = "NOKORI_RELINKING_CHECK"


def marked_gmp(downloads, path):
    """GMP with a change that shows when the program runs: asked by a variable, the library says that it is there.
    A string alone would not do: nothing refers to it, and the linker of Linux leaves it out."""
    change = """
#include <stdlib.h>
#include <unistd.h>
__attribute__((constructor)) static void nokori_relinking_check(void)
{
    static const char said[] = "%s\\n";
    if (getenv("%s") && write(2, said, sizeof said - 1) < 0)
        abort();
}
""" % (MARKER, MARKER_ASKED)
    file = "gmp-%s/mpn/generic/mul.c" % pins.GMP_VERSION
    with tarfile.open(os.path.join(downloads, pins.GMP_SOURCE)) as given, tarfile.open(path, "w:xz", preset=0) as changed:
        for m in given:
            data = given.extractfile(m).read() if m.isreg() else None
            if m.name == file:
                data += change.encode()
                m.size = len(data)
                file = None
            changed.addfile(m, io.BytesIO(data) if data is not None else None)
    require(file is None, "GMP's source has no mul.c")


def compile_offline(target, downloads, source, out, changed_gmp):
    arguments = ["build", "--downloads", downloads, "--source", source, "--out", out, "--no-network", "--relink", changed_gmp]
    script = os.path.join(HERE, "build.py")
    if target.startswith("macos-"):
        # The directory is the same for everybody on this machine: only the one that this build made is removed.
        token = secrets.token_hex(16)
        run(["/usr/bin/sandbox-exec", "-p", OFFLINE, sys.executable, "-B", script, *arguments, "--owner", token])
        remove_owned(build.WORK["macos"], token)
        return
    ledger = os.path.join(downloads, "acquisitions.jsonl")
    acquire_by(["docker", "pull", "--quiet", pins.ALPINE_IMAGE], ledger)
    with Owned() as own:
        prepared = own.container(["docker", "create", pins.ALPINE_IMAGE, "sleep", "1800"])
        run(["docker", "start", prepared])
        acquire_by(["docker", "exec", prepared, "apk", "add", "--no-progress", *pins.ALPINE_PACKAGES], ledger)
        image = own.image(["docker", "commit", prepared])
        mounts = [x for path in (HERE, downloads, source, changed_gmp) for x in ("-v", "%s:%s:ro" % (path, path))]
        builder = own.container(["docker", "create", "--network", "none", *mounts, "-v", "%s:%s" % (out, out), image, "sh", "-c",
                                 'python3 -B "$@"; status=$?; chown -R %d:%d "%s"; exit $status' % (os.getuid(), os.getgid(), out), "sh", script, *arguments])
        run(["docker", "start", "--attach", builder])


class Owned:
    """The containers and the image of one build, by the ids that Docker gave them when they were made. Nothing is
    looked for by name, so nothing of anybody else can be used or removed."""

    def __init__(self):
        self.made = []

    def container(self, argv):
        return self.keep("container", run(argv), r"[0-9a-f]{64}")

    def image(self, argv):
        return self.keep("image", run(argv), r"sha256:[0-9a-f]{64}")

    def keep(self, kind, said, form):
        made = said.strip()
        require(re.fullmatch(form, made), "docker names no %s: %r" % (kind, made))
        self.made.append((kind, made))
        return made

    def __enter__(self):
        return self

    def __exit__(self, kind, _value, _trace):
        left = []
        for what, made in reversed(self.made):
            argv = ["docker", "rm", "--force", made] if what == "container" else ["docker", "rmi", made]
            p = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            if p.returncode != 0:
                left.append("%s %s: %s" % (what, made, p.stdout.decode("utf-8", "replace").strip()))
        if left and kind is None:
            raise Refused("the build left something behind: %s" % "; ".join(left))
        if left:
            print("also left behind: %s" % "; ".join(left), file=sys.stderr)


def remove_owned(directory, token):
    mark = os.path.join(directory, build.OWNER)
    require(not os.path.islink(directory) and os.path.isfile(mark) and read_text(mark) == token, "%s is not the directory that this build made; it stays" % directory)
    shutil.rmtree(directory)


def relinking():
    text = read_text(os.path.join(HERE, "RELINKING.md"))
    for key, value in {"GMP_VERSION": pins.GMP_VERSION, "GMP_SOURCE": pins.GMP_SOURCE, "GMP_DIRECTORY": "gmp-" + pins.GMP_VERSION, "GHC_VERSION": pins.GHC_VERSION,
                       "CABAL_VERSION": pins.CABAL_VERSION, "ALPINE_IMAGE": pins.ALPINE_IMAGE, "ALPINE_PACKAGES": " ".join(pins.ALPINE_PACKAGES)}.items():
        text = text.replace("@%s@" % key, value)
    require("@" not in text.replace("alpine:3.23@sha256", ""), "RELINKING.md has a name that nothing fills in")
    return text


def notice(version, target):
    return """# Notices

%s %s for %s. nokori itself is under the MIT License (`%s/LICENSE`).

The program contains code of other projects. `COMPONENTS.tsv` lists them with their licences and says which directory
here has the texts. A file `NOTICES-IN-SOURCE.txt` holds the comments of a package's source that name a copyright holder
or a dedication to the public domain. It was made by a search and may miss one; the source in `sources/packages/` is the
authority.

GMP is under the LGPL. Its source, and how to build nokori with a changed GMP, are in `sources/` and `RELINKING.md`.

`../share/nokori-meter/ca-bundle.crt` is Mozilla's list of root certificates as curl extracts it, unchanged, under the
Mozilla Public License 2.0. The file names its source.
""" % (COMMAND, version, target, PRODUCT)


def assemble(tree, target, tag, state, checkout, source_sha, tooling_sha, downloads, out, source_archive):
    """Fills TREE with the files of the archive."""
    version = tag[1:]
    packages = lock.read_lock()
    hackage = ["%s-%s" % (p.name, p.version) for p in packages if p.use == "program"]
    plan = json.loads(read_text(os.path.join(out, "plan.json")))
    built = json.loads(read_text(os.path.join(out, "build-info.json")))
    macos = target.startswith("macos-")
    observed = {}
    for part in ("nokori", "launcher"):
        with open(os.path.join(out, part + ".map"), encoding="utf-8", errors="replace") as f:
            observed[part] = inventory.observe(f.read(), macos, build.WORK[target.split("-")[0]], plan)
        write_text(os.path.join(out, "observed-%s.tsv" % part), inventory.observed_table(observed[part]))
    inventory.check_observed(observed["nokori"], target, hackage, pins.GHC_LIBRARIES)
    inventory.check_launcher(observed["launcher"], target)
    build.check_tools(built["tools"], target)

    for source, place in (("launcher", "bin/nokori"), ("nokori", "libexec/nokori-meter/nokori")):
        os.makedirs(os.path.dirname(os.path.join(tree, place)))
        shutil.copy(os.path.join(out, source), os.path.join(tree, place))
    os.makedirs(os.path.join(tree, "share/nokori-meter"))
    shutil.copy(os.path.join(downloads, "ca-bundle.crt"), os.path.join(tree, "share/nokori-meter/ca-bundle.crt"))

    licences = os.path.join(tree, "licenses")
    def ghc_text(library):
        # The compiler's licence covers its runtime system.
        with open(os.path.join(out, "ghc-licences", "ghc-" + pins.GHC_VERSION if library.startswith("rts-") else library), "rb") as f:
            return f.read()
    with open(os.path.join(checkout, "LICENSE"), "rb") as f:
        files = inventory.licence_files(target, version, downloads, ghc_text, f.read(), notice(version, target), relinking())
    for path, data in files.items():
        os.makedirs(os.path.dirname(os.path.join(licences, path)), exist_ok=True)
        with open(os.path.join(licences, path), "xb") as f:
            f.write(data)
    sources = os.path.join(licences, "sources")
    shutil.copytree(os.path.join(downloads, "packages"), os.path.join(sources, "packages"))
    shutil.copy(os.path.join(downloads, pins.GMP_SOURCE), sources)
    shutil.copy(source_archive, os.path.join(sources, "nokori-meter-source.tar.gz"))
    export_scripts(tooling_sha, os.path.join(sources, "release-scripts.tar.gz"))
    write_json(os.path.join(licences, "BUILD-INFO.json"), {
        "product": PRODUCT, "command": COMMAND, "version": version, "target": target, "state": state, "tag": tag if state == "tagged" else None,
        "source_sha": source_sha, "tooling_sha": tooling_sha, "macos_minimum": pins.MACOS_MINIMUM if macos else None, "tools": built["tools"],
        "sha256": {place: sha256_file(os.path.join(tree, place)) for place in ("bin/nokori", "libexec/nokori-meter/nokori", "share/nokori-meter/ca-bundle.crt")}})


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("source", "source-sha", "tooling-sha", "tag", "downloads", "build", "dist"):
        ap.add_argument("--" + name, required=True)
    ap.add_argument("--state", choices=("candidate", "tagged"), required=True)
    a = ap.parse_args()
    try:
        target = host_target()
        checkout, downloads, base = (os.path.abspath(p) for p in (a.source, a.downloads, a.build))
        check_source(checkout, a.source_sha)
        require(a.tag == "v" + declared_version(checkout), "the source declares %s, not %s" % (declared_version(checkout), a.tag))
        inventory.reviewed(lock.LOCK)
        require(not os.path.lexists(base), "%s exists" % base)
        out, tree = os.path.join(base, "out"), os.path.join(base, "tree")
        os.makedirs(out)
        os.makedirs(tree)
        source = os.path.join(base, "nokori-meter-source.tar.gz")
        export(checkout, a.source_sha, PRODUCT + "-" + a.tag[1:], source)
        build.acquire(target, downloads)
        changed = os.path.join(base, "gmp-marked.tar.xz")
        marked_gmp(downloads, changed)
        compile_offline(target, downloads, source, out, changed)
        if os.path.exists(os.path.join(downloads, "acquisitions.jsonl")):
            shutil.copy(os.path.join(downloads, "acquisitions.jsonl"), out)
        assemble(tree, target, a.tag, a.state, checkout, a.source_sha, a.tooling_sha, downloads, out, source)
        check_source(checkout, a.source_sha)
        os.makedirs(a.dist, exist_ok=True)
        file = os.path.join(a.dist, asset_name(a.tag, target))
        archive.pack(tree, file)
        print("%s  %s" % (sha256_file(file), file))
    except Refused as e:
        sys.exit("package: %s" % e)


if __name__ == "__main__":
    main()
