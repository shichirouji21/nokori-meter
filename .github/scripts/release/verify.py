"""Checks an unpacked archive against what this repository says it must hold. Nothing of it is run here.

What is expected comes from the lock, pins.py, inventory.py and the source checkout, never from the archive."""

import gzip
import json
import os
import re
import stat
import sys
import tempfile

import binary
import build
import inventory
import lock
import package
import pins
from common import COMMAND, PRODUCT, Refused, read_text, require, run, sha256_bytes, sha256_file

PROGRAM = "libexec/nokori-meter/nokori"
LAUNCHER = "bin/nokori"
BUNDLE = "share/nokori-meter/ca-bundle.crt"
SYSTEM = {
    PROGRAM: {"/usr/lib/libSystem.B.dylib", "/usr/lib/libiconv.2.dylib", "/usr/lib/libcharset.1.dylib", "/usr/lib/libffi.dylib",
              "/System/Library/Frameworks/Security.framework/Versions/A/Security"},
    LAUNCHER: {"/usr/lib/libSystem.B.dylib"},
}
# Places of a build machine or a package manager that no executable may name.
FOREIGN = re.compile(rb"/nix/store/|/opt/homebrew|/usr/local/(?:Cellar|opt|lib)/|/Users/|/home/(?!buildozer/aports/)|/opt/hostedtoolcache|/runner/")


def entries(tree):
    found = {}
    for directory, below, files in os.walk(tree):
        for name in below + files:
            path = os.path.join(directory, name)
            mode = os.lstat(path).st_mode
            require(stat.S_ISREG(mode) or stat.S_ISDIR(mode), "%s is neither a file nor a directory" % os.path.relpath(path, tree))
            if stat.S_ISREG(mode):
                found[os.path.relpath(path, tree)] = stat.S_IMODE(mode)
    return found


def check_layout(tree):
    """The files outside the licence texts are exactly the expected ones, and every file has the mode it should have."""
    found = entries(tree)
    expected = {LAUNCHER, PROGRAM, BUNDLE, "licenses/BUILD-INFO.json"}
    expected |= {"licenses/sources/" + n for n in (pins.GMP_SOURCE, "nokori-meter-source.tar.gz", "release-scripts.tar.gz")}
    expected |= {"licenses/sources/packages/%s-%s.%s" % (p.name, p.version, end) for p in lock.read_lock() for end in ("tar.gz", "cabal")}
    held = {f for f in found if not f.startswith("licenses/") or f.startswith("licenses/sources/") or f == "licenses/BUILD-INFO.json"}
    compare(held, expected)
    modes = sorted(f for f, m in found.items() if m != (0o755 if f in (LAUNCHER, PROGRAM) else 0o644))
    require(not modes, "wrong permissions: %s" % ", ".join(modes[:5]))


def compare(found, expected):
    missing, extra = sorted(expected - found), sorted(found - expected)
    require(not missing, "missing from the archive: %s" % ", ".join(missing[:5]))
    require(not extra, "not expected in the archive: %s" % ", ".join(extra[:5]))


def check_program(tree, place, target):
    system, cpu = target.split("-")
    path = os.path.join(tree, place)
    p = binary.read_program(path)
    require((p.system, p.cpu) == (system, cpu), "%s is for %s-%s, not %s" % (place, p.system, p.cpu, target))
    if system == "linux":
        require(p.static, "%s needs a loader or shared libraries" % place)
    else:
        require(p.minimum == pins.MACOS_MINIMUM, "%s is built for macOS %s, not %s" % (place, p.minimum, pins.MACOS_MINIMUM))
        require(not p.search, "%s has library search paths: %s" % (place, ", ".join(p.search)))
        require(not p.deferred, "%s lacks code that it needs, which would show only in use: %s" % (place, ", ".join(p.deferred[:3])))
        require(set(p.needs) <= SYSTEM[place], "%s needs a library that macOS does not have: %s" % (place, ", ".join(sorted(set(p.needs) - SYSTEM[place]))))
    with open(path, "rb") as f:
        named = FOREIGN.search(f.read())
    require(not named, "%s names a place of a build machine: %s" % (place, named and named.group(0).decode()))


def check_sources(tree, checkout, source_sha, tooling_sha, version):
    sources = os.path.join(tree, "licenses/sources")
    require(sha256_file(os.path.join(sources, pins.GMP_SOURCE)) == pins.GMP_SHA256, "the source of GMP is not the pinned one")
    for p in lock.read_lock():
        for end, sha256 in (("tar.gz", p.source), ("cabal", p.metadata)):
            name = "%s-%s.%s" % (p.name, p.version, end)
            require(sha256_file(os.path.join(sources, "packages", name)) == sha256, "the source %s is not the locked one" % name)
    with tempfile.TemporaryDirectory() as d:
        own, scripts = os.path.join(d, "source.tar.gz"), os.path.join(d, "scripts.tar.gz")
        package.export(checkout, source_sha, "%s-%s" % (PRODUCT, version), own)
        package.export_scripts(tooling_sha, scripts)
        require(same_content(own, os.path.join(sources, "nokori-meter-source.tar.gz")), "the source of nokori is not that of %s" % source_sha)
        require(same_content(scripts, os.path.join(sources, "release-scripts.tar.gz")), "the release scripts are not those of %s" % tooling_sha)


# What has to be there whatever inventory.py says, and words that it has to have. Written down from the licences and not
# computed, so that something that the producer forgets is missed here.
REQUIRED = {
    "NOTICE.md": ("LGPL", "Mozilla Public License 2.0", "RELINKING.md"),
    "RELINKING.md": ("LGPL, version 3 or later", "gmp-6.3.0.tar.xz", "build.py build", "libexec/nokori-meter/nokori"),
    "COMPONENTS.tsv": ("gmp\t6.3.0\tLGPL-3.0-or-later or GPL-2.0-or-later", "mozilla-ca-certificates\t2026-12-03\tMPL-2.0"),
    "nokori-meter/LICENSE": ("MIT License", "shichirouji21"),
    "gmp/COPYING.LESSERv3": ("GNU LESSER GENERAL PUBLIC LICENSE", "Version 3, 29 June 2007", "Combined Works"),
    "gmp/COPYINGv3": ("GNU GENERAL PUBLIC LICENSE", "Version 3, 29 June 2007"),
    "gmp/COPYINGv2": ("GNU GENERAL PUBLIC LICENSE", "Version 2, June 1991"),
    "mozilla-ca-certificates/LICENSE": ("Mozilla Public License Version 2.0",),
    "works/xxHash/LICENSE": ("Yann Collet",), "works/md5-plumb/LICENSE": ("Colin Plumb",), "works/singletons/LICENSE": ("Richard Eisenberg",), "works/lens/LICENSE": ("Edward Kmett",),
    "works/unicode-character-database/LICENSE": ("UNICODE LICENSE V3",), "works/unicode-data-ghc/LICENSE": ("Composewell",), "works/bsd-execvp/LICENSE": ("Regents of the University of California",),
    "works/cc0/LICENSE": ("CC0 1.0 Universal",), "haskell/toml-parser-templates/LICENSE-alex": ("Simon Marlow",), "haskell/toml-parser-templates/LICENSE-happy": ("Simon Marlow",),
    "haskell/crypton-1.0.6/NOTICES-IN-SOURCE.txt": ("Google Inc.", "Cryptography Research, Inc.", "The Android Open Source Project", "Samuel Neves"),
    "haskell/unix-time-0.4.17/NOTICES-IN-SOURCE.txt": ("The FreeBSD Foundation", "Nexenta Systems", "Kungliga Tekniska"),
    "haskell/streaming-commons-0.2.3.1/NOTICES-IN-SOURCE.txt": ("hoehrmann.de",), "haskell/hashable-1.5.1.0/NOTICES-IN-SOURCE.txt": ("Yann Collet",),
}
REQUIRED_ON_LINUX = {
    "works/musl/LICENSE": ("Rich Felker", "MIT license"), "works/libffi/LICENSE": ("libffi", "Anthony Green"), "works/dlmalloc/LICENSE": ("Doug Lea",), "works/llvm-elf-relocations/LICENSE": ("University of Illinois",),
    "works/gcc-runtime/COPYING.RUNTIME": ("GCC RUNTIME LIBRARY EXCEPTION",), "works/gcc-runtime/COPYING3": ("GNU GENERAL PUBLIC LICENSE", "Version 3, 29 June 2007"),
}


def check_required(tree, target):
    for path, words in dict(REQUIRED, **(REQUIRED_ON_LINUX if target.startswith("linux-") else {})).items():
        file = os.path.join(tree, "licenses", path)
        require(os.path.isfile(file), "required, and not there: licenses/%s" % path)
        with open(file, encoding="utf-8", errors="replace") as f:
            text = re.sub(r"\s+", " ", f.read())
        absent = [w for w in words if re.sub(r"\s+", " ", w) not in text]
        require(not absent, "licenses/%s does not have the words %r" % (path, absent))
    for p in lock.read_lock():
        place = os.path.join(tree, "licenses/haskell/%s-%s" % (p.name, p.version))
        require(p.use != "program" or os.path.isdir(place) and any(re.match(r"(licen[cs]e|copying)", n, re.I) for n in os.listdir(place)), "required, and not there: a licence of %s" % p.name)


def same_content(one, other):
    """Two .tar.gz files hold the same archive. How it is compressed depends on the machine."""
    try:
        with gzip.open(one, "rb") as a, gzip.open(other, "rb") as b:
            return a.read() == b.read()
    except (OSError, EOFError):
        return False


def check_licences(tree, target, version, checkout):
    """Every notice is, byte for byte, what the verified sources give. Returns {path: checksum} for the receipt."""
    base = os.path.join(tree, "licenses")

    def ghc_text(library):
        path = os.path.join(base, "ghc", library, "LICENSE")
        require(os.path.isfile(path), "missing from the archive: licenses/ghc/%s/LICENSE" % library)
        with open(path, "rb") as f:
            return f.read()
    with open(os.path.join(checkout, "LICENSE"), "rb") as f:
        files = inventory.licence_files(target, version, os.path.join(base, "sources"), ghc_text, f.read(), package.notice(version, target), package.relinking())
    found = {f[len("licenses/"):] for f in entries(tree) if f.startswith("licenses/") and not f.startswith("licenses/sources/") and f != "licenses/BUILD-INFO.json"}
    compare({"licenses/" + f for f in found}, {"licenses/" + f for f in files})
    digests = {f: sha256_bytes(data) for f, data in files.items()}
    other = sorted(f for f, digest in digests.items() if sha256_file(os.path.join(base, f)) != digest)
    require(not other, "not what the verified sources give: %s" % ", ".join("licenses/" + f for f in other[:5]))
    return digests


def check_trust(tree):
    path = os.path.join(tree, BUNDLE)
    require(sha256_file(path) == pins.CA_SHA256, "the certificates are not the pinned ones")
    number = read_text(path).count("-----BEGIN CERTIFICATE-----")
    require(number == pins.CA_CERTIFICATES, "%d certificates, %d expected" % (number, pins.CA_CERTIFICATES))


def check_info(tree, target, version, state, source_sha, tooling_sha):
    info = json.loads(read_text(os.path.join(tree, "licenses/BUILD-INFO.json")))
    expected = {"product": PRODUCT, "command": COMMAND, "version": version, "target": target, "state": state, "tag": "v" + version if state == "tagged" else None,
                "source_sha": source_sha, "tooling_sha": tooling_sha}
    wrong = sorted(k for k, v in expected.items() if info.get(k) != v)
    require(not wrong, "BUILD-INFO.json is about another build: %s" % ", ".join("%s is %r" % (k, info.get(k)) for k in wrong))
    for place in (LAUNCHER, PROGRAM, BUNDLE):
        require(info["sha256"].get(place) == sha256_file(os.path.join(tree, place)), "%s is not the file that was built" % place)
    return info


def check_signatures(tree, target):
    """macOS on Apple silicon ends a program whose signature does not fit it. Only macOS can check one."""
    if target.startswith("macos-") and sys.platform == "darwin":
        for place in (LAUNCHER, PROGRAM):
            try:
                run(["/usr/bin/codesign", "--verify", "--strict", os.path.join(tree, place)])
            except Refused:
                raise Refused("the signature of %s does not fit it" % place)


def check_tree(tree, target, version, state, source_sha, tooling_sha, checkout):
    """Every check of the files, in an order in which each fault shows as itself. Returns BUILD-INFO.json and the
    checksums of the notices."""
    check_layout(tree)
    for place in (LAUNCHER, PROGRAM):
        check_program(tree, place, target)
    check_trust(tree)
    check_sources(tree, checkout, source_sha, tooling_sha, version)
    notices = check_licences(tree, target, version, checkout)
    check_required(tree, target)
    info = check_info(tree, target, version, state, source_sha, tooling_sha)
    build.check_tools(info["tools"], target)
    check_signatures(tree, target)
    return info, notices
