"""Builds one portable archive of a commit, natively, from its clean checkout.

  python3 package.py --source CHECKOUT --source-sha SHA --tooling-sha SHA --tag vX.Y.Z --state candidate|tagged
                     --downloads DIR --build DIR --dist DIR

The archive goes to --dist, what the checks need of the build (its test program, its plan, its maps) to --build.
Fetching comes first, also of the upstream sources that the notices are read from (DIR/notices). Then those sources
are searched for works of others, and only then the build runs, without a network, on Linux in a container of the pinned
Alpine image."""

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
import mapping
import pins
import scan
import sources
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


# In the downloads: what only the notices need.
NOTICES = "notices"


def upstream(kind, fetched, directory):
    """The sources that notices are read from, for the writer (inventory.Upstream) or for a reader (sources.Sources)."""
    return kind(fetched, os.path.join(directory, "packages"), os.path.join(directory, pins.GMP_SOURCE))


def origins(target):
    """What is known about code whose origin states no licence, or another one than the package that distributes it. The
    owner decided to say this and no more. Each archive speaks of what its own program has."""
    intel = target == "linux-x64"
    return """## Code whose origin states no licence

The package crypton, from which nokori has its cryptography, contains code that follows %s:

- Its portable AES (`cbits/aes/generic.c` in its source) follows the tutorial "Advanced Encryption Standard (AES)" at
  http://www.progressive-coding.com/tutorial.php?id=0, as archived on 2007-12-25
  (https://web.archive.org/web/20071225102048/http://www.progressive-coding.com/tutorial.php?id=0). The page names no
  licence. The project SlowAES names Laurent Haan as the author of the C code there.
%s
crypton distributes %s under its own licence, BSD-3-Clause, which is `haskell/crypton-1.0.6/LICENSE`.

GHC's runtime system has a work-stealing queue, `rts/WSDeque.c`. The file says: "This implementation closely follows the
C11 implementation presented in" the paper "Correct and Efficient Work-Stealing for Weak Memory Models" by N.M. L\u00ea,
A. Pop, A. Cohen and F.Z. Nardelli (PPoPP 2013, https://doi.org/10.1145/2442516.2442524). A comparison shows the
statements of the paper's figure in the same order, and five of its comments. The paper says "Copyright \u00a9 2013 ACM".
It has ACM's words on copies "for personal or classroom use" and states no software licence. GHC distributes the file
under its own licence, BSD-3-Clause, which is `ghc/rts-1.0.2/LICENSE`.

## Code whose origin names another licence

GHC's library bytestring has the file `cbits/itoa.c`, which writes whole numbers. Its head says
"inspired by: http://www.jb.man.ac.uk/~slowe/cpp/itoa.html". That page, as archived on 2010-03-12
(https://web.archive.org/web/20100312021317/http://www.jb.man.ac.uk/~slowe/cpp/itoa.html), shows the routine with the
words "Written by Luk\u00e1s Chmela" and "Released under GPLv3." An earlier repository of the author of bytestring's builder,
https://github.com/meiersi/system-io-write, has the same notice in its `cbits/itoa.c`. bytestring distributes the file
under its own licence, BSD-3-Clause, which is `ghc/bytestring-0.12.2.0/LICENSE`.
%s""" % ("two origins that state no licence" if intel else "an origin that states no licence",
       """- Its function `gfmul_pclmuldq` (`cbits/aes/x86ni.c`) follows figure 5 of Intel's paper 323640, "Intel Carry-Less
  Multiplication Instruction and its Usage for Computing the GCM Mode". The paper grants no licence.
""" if intel else "", "both" if intel else "it", """
The package hourglass reads the clock of macOS in `cbits/unix.c`. The file names
http://stackoverflow.com/questions/5167269. A comparison shows that its code for macOS is that of an answer there by the
user jbenet, https://stackoverflow.com/a/6725161. Stack Overflow gives the answer under CC BY-SA 3.0,
https://creativecommons.org/licenses/by-sa/3.0/. hourglass distributes the file under its own licence, BSD3, which is
`haskell/hourglass-0.2.12/LICENSE`.
""" if target.startswith("macos-") else """
GHC's library text counts bits with the function `popcount16` in `cbits/measure_off.c`. The file says "Taken from
https://en.wikipedia.org/wiki/Hamming_weight". A comparison shows three of its statements, with their comments, word for
word in that article by the authors of Wikipedia, https://en.wikipedia.org/w/index.php?title=Hamming_weight&oldid=1007903004.
Wikipedia gave its text of that time under CC BY-SA 3.0, https://creativecommons.org/licenses/by-sa/3.0/. text distributes
the file under its own licence, BSD-2-Clause, which is `ghc/text-2.1.3/LICENSE`.
""" if intel else "")


def reference_code(target):
    """What is known about code that follows a published implementation which its package does not name, where a row alone
    does not say it. Each archive speaks of what its own program has."""
    return "" if not target.startswith("linux-") else """
## Code whose package names a paper and not the implementation

GHC's library bytestring writes floating-point numbers with the algorithm Ryu. Its modules for that
(`Data.ByteString.Builder.RealFloat` and those below it) name Lawrence Wu and the paper on the algorithm. A comparison
shows names, constants and comments of the reference implementation by Ulf Adams, https://github.com/ulfjack/ryu, in
them, and its values in four tables of powers of five in `cbits/aligned-static-hs-data.c`. The tables are in this
program. The modules are not.

The files of the reference implementation begin with "Copyright 2018 Ulf Adams". They say that their contents "may be
used under the terms of the Apache License, Version 2.0" or, alternatively, "may be used under the terms of the Boost
Software License, Version 1.0". Both texts are in `works/ryu/`, with the head of one of the files.
"""


def native_notice(target):
    shared = """## Source files and tables

GHC copies `utils/fs/fs.c` and `fs.h` into its runtime and ghc-internal. Their notices are in `works/ghc-utils-fs/`.
The xxHash headers in GHC and hashable use a table from FARSH. See `works/xxHash/` and `works/FARSH/LICENSE`
(Bulat-Ziganshin/FARSH, commit d74ef3a21cd4cde0a97639ec400f42c6169cca93).

"""
    if target == "macos-arm64":
        return shared + "The program uses the system libffi on macOS.\n\n"
    linux = """The Linux notices cover both the launcher and the program. They include possible inputs for both CPUs.
A path here does not mean that every build used it. The linker identifies objects but cannot tell us
exactly which header code remains.

- `works/libffi/` includes the shared, assembly and header notices from GHC's libffi 3.4.6 source.
  The version field in ffi.h.in is the upstream template. The allocator has its own entry under `works/dlmalloc/`.
- `works/musl/` has the overall COPYRIGHT and the terms in individual files of musl 1.2.5, including
  the two conditions and disclaimer for TRE, the Sun math notices and the Arm sources.
- `works/gcc-runtime/` includes GCC 15.2.0's runtime exception and the notices of files that state it.
  The lse.S notice also covers lse-init.c. The soft-fp arithmetic sources and include/longlong.h
  instead give permission to link and distribute compiled combinations under their own terms.
  See `works/gcc-soft-fp/` for those permissions and the LGPL version 2.1.

"""
    if target == "linux-arm64":
        linux += """The compiler configuration header gcc/config/aarch64/aarch64.h has its own terms in `works/gcc-config/`.
It does not state the runtime exception. Its CLEAR_INSN_CACHE definition declares and calls a function
implemented in libgcc/config/aarch64/sync-cache.c. The runtime sources state the exception.
The build has no preprocessor trace to establish which definitions expanded.

"""
    return shared + linux


def notice(version, target):
    ghc, suffixes = pins.NOTICE_SOURCES["ghc"], pins.NOTICE_SOURCES[mapping.SUFFIX_LIST[1]]
    _https, _, _host, owner, name, commit, path = suffixes.url.split("/", 6)
    return """# Notices

%s %s for %s. nokori itself is under the MIT License (`%s/LICENSE`).

The program contains code of other projects. `COMPONENTS.tsv` lists them with the licence that the source of each
declares, and says which directory here has the texts. Where a text says something else than the declaration, the last
column says what. A file `NOTICES-IN-SOURCE.txt` holds the comments and lines of a source that name a copyright holder
or a dedication to the public domain, below the names of the files that they are in. It was made by a search and may miss
one; the source is the authority.

The sources of the Haskell packages are in `sources/packages/`, each unchanged. That directory also has the packages that
only serve to build or test nokori. Nothing of them is in the program, except for the parser generators
%s: their templates are in the parser of toml-parser, and `COMPONENTS.tsv` lists them. Each of these
packages has its licence inside, except for happy-lib, to which happy's applies (`haskell/happy-lib-2.2/LICENSE`).

The libraries that come with GHC %s, and its runtime system, were read in GHC's source, which is not in this archive:
%s
(SHA-256 %s).

## GMP

GMP is under the LGPL. Its source, and how to build nokori with a changed GMP, are in `sources/` and `RELINKING.md`.

## The Public Suffix List

The program contains Mozilla's Public Suffix List, under the Mozilla Public License 2.0. The package http-client has it
as a lookup table (`Network.PublicSuffixList.DataStructure`), which the generator of the package publicsuffixlist made
from the unmodified list on 2015-04-29. The list, which is the source of that table, is
`sources/%s`. Upstream it is `%s`
in https://github.com/%s/%s at the commit %s
(SHA-256 %s).

You may use, change and pass on that file under the Mozilla Public License 2.0, whose text is
`works/public-suffix-list/LICENSE`. The licence of nokori does not limit your rights in it. The code that reads the table
is publicsuffixlist by Myles C. Maxfield, `works/publicsuffixlist/LICENSE`.

%s
## The certificates

`../share/nokori-meter/ca-bundle.crt` is Mozilla's list of root certificates as curl extracts it, unchanged, under the
Mozilla Public License 2.0 (`mozilla-ca-certificates/LICENSE`). There is no other source of it here, because the file is
text that can be read and changed as it is, and it names its licence and the file of Mozilla that it was made from.
""" % (COMMAND, version, target, PRODUCT, "%s and %s" % (", ".join(mapping.GENERATORS[:-1]), mapping.GENERATORS[-1]), pins.GHC_VERSION, ghc.url, ghc.sha256, mapping.SUFFIX_LIST[0], path, owner, name, commit, suffixes.sha256, native_notice(target) + origins(target) + reference_code(target))


def assemble(tree, target, tag, state, checkout, source_sha, tooling_sha, downloads, out, source_archive):
    """Fills TREE with the files of the archive."""
    version = tag[1:]
    packages = lock.read_lock()
    hackage = ["%s-%s" % (p.name, p.version) for p in packages if p.use == "program"]
    plan = json.loads(read_text(os.path.join(out, "plan.json")))
    built = json.loads(read_text(os.path.join(out, "build-info.json")))
    macos = target.startswith("macos-")
    observed, work = {}, build.WORK[target.split("-")[0]]
    members = {}
    for part in ("nokori", "launcher"):
        with open(os.path.join(out, part + ".map"), encoding="utf-8", errors="replace") as f:
            link_map = f.read()
        observed[part] = inventory.observe(link_map, macos, work, plan)
        if part == "nokori" or not macos:
            table = inventory.objects_table(link_map, macos, work, plan)
            write_text(os.path.join(out, "observed-objects.tsv" if part == "nokori" else "launcher-objects.tsv"), table)
            if not macos:
                members[part] = inventory.native_objects(table, part == "launcher")
        if part == "nokori":
            inventory.check_absent(link_map, macos, work, plan)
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
    with open(os.path.join(checkout, "LICENSE"), "rb") as f:
        files = inventory.licence_files(target, version, upstream(inventory.Upstream, os.path.join(downloads, NOTICES), downloads), f.read(), notice(version, target), relinking())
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
        "native_objects": members or None,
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
        scan.check_recorded(checkout)
        require(not os.path.lexists(base), "%s exists" % base)
        out, tree = os.path.join(base, "out"), os.path.join(base, "tree")
        os.makedirs(out)
        os.makedirs(tree)
        source = os.path.join(base, "nokori-meter-source.tar.gz")
        export(checkout, a.source_sha, PRODUCT + "-" + a.tag[1:], source)
        build.acquire(target, downloads)
        sources.fetch_all(os.path.join(downloads, NOTICES))
        print("%d leads to works of others in the sources, each answered" % sum(map(len, scan.check(upstream(sources.Sources, os.path.join(downloads, NOTICES), downloads), checkout).values())))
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
