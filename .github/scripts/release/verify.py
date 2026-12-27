"""Checks an unpacked archive against what this repository says it must hold. Nothing of it is run here.

What is expected comes from the lock, pins.py, the upstream sources and the source checkout, never from the archive.
Whether the notices are right is decided by notices.py. That they can be made again from the same sources, byte for byte,
is asked here as well, and shows something else: that the build is repeatable and nothing was taken away afterwards."""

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
import mapping
import native
import notices
import package
import pins
import scan
import sources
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
    expected |= {"licenses/sources/" + n for n in (pins.GMP_SOURCE, "nokori-meter-source.tar.gz", "release-scripts.tar.gz", mapping.SUFFIX_LIST[0])}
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


def check_shipped_sources(tree):
    held = os.path.join(tree, "licenses/sources")
    require(sha256_file(os.path.join(held, pins.GMP_SOURCE)) == pins.GMP_SHA256, "the source of GMP is not the pinned one")
    for p in lock.read_lock():
        for end, sha256 in (("tar.gz", p.source), ("cabal", p.metadata)):
            name = "%s-%s.%s" % (p.name, p.version, end)
            require(sha256_file(os.path.join(held, "packages", name)) == sha256, "the source %s is not the locked one" % name)


def check_sources(tree, checkout, source_sha, tooling_sha, version):
    held = os.path.join(tree, "licenses/sources")
    check_shipped_sources(tree)
    with tempfile.TemporaryDirectory() as d:
        own, scripts = os.path.join(d, "source.tar.gz"), os.path.join(d, "scripts.tar.gz")
        package.export(checkout, source_sha, "%s-%s" % (PRODUCT, version), own)
        package.export_scripts(tooling_sha, scripts)
        require(same_content(own, os.path.join(held, "nokori-meter-source.tar.gz")), "the source of nokori is not that of %s" % source_sha)
        require(same_content(scripts, os.path.join(held, "release-scripts.tar.gz")), "the release scripts are not those of %s" % tooling_sha)


# What has to be there whatever the other checks say, and words that it has to have. Written down from the licences and not
# computed, so that something that is missing from what all of them read is missed here. A word belongs to one obligation; what a
# row says is asked for with the name of its component, because another row may say the same.
REQUIRED = {
    "works/FARSH/LICENSE": ("2015-16 Bulat Ziganshin", "Permission is hereby granted, free of charge"),
    "works/ghc-utils-fs/fs.c.txt": ("Tamar Christina 2018-2019",), "works/ghc-utils-fs/fs.h.txt": ("Tamar Christina 2018-2019",),
    "works/openexr-half/LICENSE": ("Copyright (c) 2002, Industrial Light & Magic, a division of Lucas", "Neither the name of Industrial Light & Magic"), "works/saarinen-keccak/LICENSE": ("Markku-Juhani O. Saarinen", "Permission is hereby granted, free of charge"),
    "works/cai-utf8/LICENSE": ("Yibo Cai", "Permission is hereby granted, free of charge"), "works/chacha-merged/LICENSE": ("D. J. Bernstein", "Public domain"),
    "NOTICE.md": ("FARSH", "except for the parser generators alex, happy and happy-lib", "to which happy's applies", "GMP is under the LGPL", "RELINKING.md", "http://www.progressive-coding.com/tutorial.php?id=0", "names no licence", "crypton distributes", "This implementation closely follows the C11 implementation presented in", "Correct and Efficient Work-Stealing for Weak Memory Models", "https://doi.org/10.1145/2442516.2442524",
                  "Copyright \u00a9 2013 ACM", "states no software licence", "GHC distributes the file under its own licence",
                  '"inspired by: http://www.jb.man.ac.uk/~slowe/cpp/itoa.html"', "Written by Luk\u00e1s Chmela", "Released under GPLv3", "https://github.com/meiersi/system-io-write", "bytestring distributes the file under its own licence", "contains Mozilla's Public Suffix List, under the Mozilla Public License 2.0", "from the unmodified list on 2015-04-29",
                  "sources/public-suffix-list/effective_tld_names.dat", "a0b418c12ff3c9878f21bff92bb174c239a9cfe3", "does not limit your rights in it", "Mozilla's list of root certificates",
                  "it names its licence and the file of Mozilla that it was made from", "ghc-9.10.3-src.tar.xz"),
    "RELINKING.md": ("LGPL, version 3 or later", "gmp-6.3.0.tar.xz", "build.py build", "libexec/nokori-meter/nokori"),
    "COMPONENTS.tsv": ("FARSH\td74ef3a\tMIT", "gmp\t6.3.0\tLGPL-3.0-or-later or GPL-2.0-or-later", "mozilla-ca-certificates\t2026-12-03\tMPL-2.0", "this is the copy in the repository of the Public Suffix List", "publicsuffixlist\t0.1\tBSD3", "public-suffix-list\tas in http-client-0.7.19\tMPL-2.0",
                       "aes-tutorial\tin crypton-1.0.6\tno licence stated by the origin; distributed by crypton under BSD-3-Clause", "a tutorial on progressive-coding.com",
                       "deque-ppopp13\tin ghc-9.10.3\tno software licence stated by the origin, which says Copyright 2013 ACM; distributed by GHC under BSD-3-Clause", "itoa-0.4\tin bytestring-0.12.2.0\tits origin says: Released under GPLv3; distributed by bytestring under BSD-3-Clause", "inspired by http://www.jb.man.ac.uk/~slowe/cpp/itoa.html"),
    "sources/public-suffix-list/effective_tld_names.dat": ("subject to the terms of the Mozilla Public", "===BEGIN ICANN DOMAINS==="),
    "nokori-meter/LICENSE": ("MIT License", "shichirouji21"),
    "gmp/COPYING.LESSERv3": ("GNU LESSER GENERAL PUBLIC LICENSE", "Version 3, 29 June 2007", "Combined Works"),
    "gmp/COPYINGv3": ("GNU GENERAL PUBLIC LICENSE", "Version 3, 29 June 2007"),
    "gmp/COPYINGv2": ("GNU GENERAL PUBLIC LICENSE", "Version 2, June 1991"),
    "mozilla-ca-certificates/LICENSE": ("Mozilla Public License Version 2.0",),
    "works/public-suffix-list/LICENSE": ("Mozilla Public License Version 2.0",), "works/publicsuffixlist/LICENSE": ("Myles C. Maxfield",),
    "works/decaf/LICENSE.txt": ("Cryptography Research, Inc.", "Permission is hereby granted, free of charge"), "works/hoehrmann-utf8/LICENSE": ("Bjoern Hoehrmann", "Permission is hereby granted, free of charge"),
    "works/time-zone-database/LICENSE": ("public domain",), "works/filepath-1.4.2.2/LICENSE": ("Neil Mitchell",), "works/musl-strndup/COPYRIGHT": ("Rich Felker",),
    "works/xxHash/LICENSE": ("Yann Collet",), "works/md5-plumb/LICENSE": ("Colin Plumb",), "works/singletons/LICENSE": ("Richard Eisenberg",), "works/lens/LICENSE": ("Edward Kmett",),
    "works/unicode-character-database/LICENSE": ("UNICODE LICENSE V3", "1991-2023 Unicode, Inc."), "works/unicode-data-ghc/LICENSE": ("Composewell",), "works/bsd-execvp/LICENSE": ("Regents of the University of California",),
    "works/cc0/LICENSE": ("CC0 1.0 Universal",), "haskell/alex-3.5.4.2/LICENSE": ("Simon Marlow",), "haskell/happy-2.2/LICENSE": ("Simon Marlow",), "haskell/happy-lib-2.2/LICENSE": ("Simon Marlow",),
    "ghc/bytestring-0.12.2.0/LICENSE": ("Don Stewart", "Duncan Coutts"), "ghc/text-2.1.3/LICENSE": ("Tom Harper",), "ghc/filepath-1.5.4.0/LICENSE": ("Neil Mitchell",), "ghc/parsec-3.1.18.0/LICENSE": ("Daan Leijen",),
    "ghc/rts-1.0.2/LICENSE": ("The Glasgow Haskell Compiler License",), "ghc/rts-1.0.2/NOTICES-IN-SOURCE.txt": ("(c) The GHC Team, 1998-2008", "Lennart Augustsson", "Galois Connections"),
    "ghc/bytestring-0.12.2.0/NOTICES-IN-SOURCE.txt": ("Koz Ross 2021", "Lawrence Wu"),
    "haskell/crypton-1.0.6/NOTICES-IN-SOURCE.txt": ("Google Inc.", "Cryptography Research, Inc.", "The Android Open Source Project", "Samuel Neves", "Public domain by Andrew M."),
    "haskell/http-client-0.7.19/NOTICES-IN-SOURCE.txt": ("Warrick Gray", "Redistributions in binary form must reproduce"),
    "haskell/unix-time-0.4.17/NOTICES-IN-SOURCE.txt": ("The FreeBSD Foundation", "Nexenta Systems", "Kungliga Tekniska"),
    "haskell/streaming-commons-0.2.3.1/NOTICES-IN-SOURCE.txt": ("hoehrmann.de",), "haskell/hashable-1.5.1.0/NOTICES-IN-SOURCE.txt": ("Yann Collet",),
}
REQUIRED_ON_LINUX = {
    "works/libffi/src/prep_cif.c.txt": ("Oracle and/or its affiliates",), "works/libffi/src/closures.c.txt": ("Plausible Labs",),
    "works/libffi/include/ffi_common.h.txt": ("Free Software Foundation",),
    "works/libffi/src/aarch64/internal.h.txt": ("Permission is hereby granted",), "works/libffi/src/x86/ffiw64.c.txt": ("Permission is hereby granted",),
    "works/musl/NOTICES.txt": ("2001-2009 Ville Laurikari", "Redistributions in binary form must reproduce", "1993 by Sun Microsystems", "2012-2020, Arm Limited"),
    "works/gcc-soft-fp/COPYING.LIB": ("Version 2.1, February 1999",),
    "works/gcc-soft-fp/soft-fp.h.txt": ("permission to link the compiled version",), "works/gcc-soft-fp/longlong.h.txt": ("permission to link the compiled version",),
    "COMPONENTS.tsv": ("ryu\tin bytestring-0.12.2.0\tApache-2.0 or BSL-1.0",), "NOTICE.md": ("the reference implementation by Ulf Adams, https://github.com/ulfjack/ryu", "The tables are in this program. The modules are not."),
    "works/ryu/COPYRIGHT": ("Copyright 2018 Ulf Adams",), "works/ryu/LICENSE-Apache2": ("Apache License", "Version 2.0, January 2004"), "works/ryu/LICENSE-Boost": ("Boost Software License - Version 1.0",),
    "works/musl/COPYRIGHT": ("Rich Felker", "MIT license"), "works/libffi/LICENSE": ("libffi", "Anthony Green"), "works/dlmalloc/LICENSE": ("Doug Lea",), "works/llvm-elf-relocations/LICENSE": ("University of Illinois",),
    "works/gcc-runtime/COPYING.RUNTIME": ("GCC RUNTIME LIBRARY EXCEPTION",), "works/gcc-runtime/COPYING3": ("GNU GENERAL PUBLIC LICENSE", "Version 3, 29 June 2007"),
}


# Words for the archive of one target only.
REQUIRED_FOR = {"linux-arm64": {"works/gcc-config/aarch64.h.txt": ("2009-2025 Free Software Foundation",),
                                "COMPONENTS.tsv": ("gcc-config\t15.2.0\tGPL-3.0-or-later", "this header does not state the runtime exception")},
                "linux-x64": {"COMPONENTS.tsv": ("intel-gfmul\tin crypton-1.0.6\tno licence stated by the origin; distributed by crypton under BSD-3-Clause", "figure 5 of Intel's paper 323640",
                                                  "popcount-article\tin text-2.1.3\tits origin says: CC BY-SA 3.0; distributed by text under BSD-2-Clause"),
                               "NOTICE.md": ("Intel's paper 323640", "grants no licence", "Taken from https://en.wikipedia.org/wiki/Hamming_weight", "oldid=1007903004", "Wikipedia gave its text of that time under CC BY-SA 3.0, https://creativecommons.org/licenses/by-sa/3.0/", "text distributes the file under its own licence")},
                "macos-arm64": {"COMPONENTS.tsv": ("mach-clock\tin hourglass-0.2.12\tits origin says: CC BY-SA 3.0; distributed by hourglass under BSD3",),
                                "NOTICE.md": ("user jbenet, https://stackoverflow.com/a/6725161", "Stack Overflow gives the answer under CC BY-SA 3.0, https://creativecommons.org/licenses/by-sa/3.0/", "hourglass distributes the file under its own licence")}}


def required(target):
    """{file in licenses/: the words that have to be in it}."""
    found = {}
    for more in (REQUIRED, REQUIRED_ON_LINUX if target.startswith("linux-") else {}, REQUIRED_FOR.get(target, {})):
        for path, words in more.items():
            found[path] = found.get(path, ()) + words
    return found


class MissingWords(Refused):
    """Keep the cause of the refusal separate from the order and rendering of its details."""

    def __init__(self, path, words):
        self.path = path
        self.words = tuple(words)
        super().__init__("licenses/%s does not have the words %r" % (path, list(self.words)))


def check_required(tree, target):
    for path, words in required(target).items():
        file = os.path.join(tree, "licenses", path)
        require(os.path.isfile(file), "required, and not there: licenses/%s" % path)
        with open(file, encoding="utf-8", errors="replace") as f:
            text = re.sub(r"\s+", " ", f.read())
        absent = [w for w in words if re.sub(r"\s+", " ", w) not in text]
        if absent:
            raise MissingWords(path, absent)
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


class Notices:
    """What the notices of an archive have to be. Read once for a run, from the sources that the archive brings, which
    check_sources compares with the lock, and from the upstream files in `fetched`."""

    def __init__(self, tree, target, version, checkout, fetched):
        base = os.path.join(tree, "licenses/sources")
        self.target, self.fetched, self.base = target, fetched, base
        check_layout(tree)
        check_shipped_sources(tree)
        evidence = package.upstream(sources.Sources, fetched, base)
        self.evidence, self.leads = evidence, scan.check(evidence, checkout)
        with open(os.path.join(checkout, "LICENSE"), "rb") as f:
            own = f.read()
        self.expected = notices.expect(evidence, target, version, own)
        self.needed = notices.stated(self.expected)
        self.given = (target, version, own, package.notice(version, target), package.relinking())
        self.made = self.make(package.upstream(inventory.Upstream, fetched, base))

    def check(self, tree):
        """The notice check by itself."""
        notices.check(self.expected, tree, self.needed)
        check_required(tree, self.target)

    def make(self, upstream):
        target, version, own, notice, relinking = self.given
        return inventory.licence_files(target, version, upstream, own, notice, relinking)

    def made_again(self, tree):
        """Every notice is, byte for byte, what the packaging makes of the same sources. Returns {path: checksum}."""
        base = os.path.join(tree, "licenses")
        bundled = "sources/" + mapping.SUFFIX_LIST[0]
        found = {f[len("licenses/"):] for f in entries(tree) if f.startswith("licenses/") and not f.startswith("licenses/sources/") and f != "licenses/BUILD-INFO.json"} | {bundled}
        compare({"licenses/" + f for f in found}, {"licenses/" + f for f in self.made})
        digests = {f: sha256_bytes(data) for f, data in self.made.items()}
        other = sorted(f for f, digest in digests.items() if sha256_file(os.path.join(base, f)) != digest)
        require(not other, "not what the verified sources give: %s" % ", ".join("licenses/" + f for f in other[:5]))
        return digests


def check_trust(tree):
    path = os.path.join(tree, BUNDLE)
    require(sha256_file(path) == pins.CA_SHA256, "the certificates are not the pinned ones")
    number = read_text(path).count("-----BEGIN CERTIFICATE-----")
    require(number == pins.CA_CERTIFICATES, "%d certificates, %d expected" % (number, pins.CA_CERTIFICATES))


def check_info(tree, target, version, state, source_sha, tooling_sha, evidence):
    info = json.loads(read_text(os.path.join(tree, "licenses/BUILD-INFO.json")))
    expected = {"product": PRODUCT, "command": COMMAND, "version": version, "target": target, "state": state, "tag": "v" + version if state == "tagged" else None,
                "source_sha": source_sha, "tooling_sha": tooling_sha}
    wrong = sorted(k for k, v in expected.items() if info.get(k) != v)
    require(not wrong, "BUILD-INFO.json is about another build: %s" % ", ".join("%s is %r" % (k, info.get(k)) for k in wrong))
    for place in (LAUNCHER, PROGRAM, BUNDLE):
        require(info["sha256"].get(place) == sha256_file(os.path.join(tree, place)), "%s is not the file that was built" % place)
    native.check_members(evidence, target, info.get("native_objects"))
    return info


def check_signatures(tree, target):
    """macOS on Apple silicon ends a program whose signature does not fit it. Only macOS can check one."""
    if target.startswith("macos-") and sys.platform == "darwin":
        for place in (LAUNCHER, PROGRAM):
            try:
                run(["/usr/bin/codesign", "--verify", "--strict", os.path.join(tree, place)])
            except Refused:
                raise Refused("the signature of %s does not fit it" % place)


def check_tree(tree, target, version, state, source_sha, tooling_sha, checkout, expected):
    """Every check of the files, in an order in which each fault shows as itself. `expected` is the Notices of the good
    archive. Returns BUILD-INFO.json and the checksums of the notices."""
    check_layout(tree)
    for place in (LAUNCHER, PROGRAM):
        check_program(tree, place, target)
    check_trust(tree)
    check_sources(tree, checkout, source_sha, tooling_sha, version)
    expected.check(tree)
    digests = expected.made_again(tree)
    info = check_info(tree, target, version, state, source_sha, tooling_sha, expected.evidence)
    build.check_tools(info["tools"], target)
    check_signatures(tree, target)
    return info, digests
