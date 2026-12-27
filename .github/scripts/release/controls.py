"""Faults planted in copies of a real, good archive tree. Each must be refused, and for its own reason: a check
that is not seen to refuse shows nothing when it is silent.

  planted   faults of the files, against every check of the files
  notices   faults of the notices, against the notice check alone: in the archive; in the code that writes the notices,
            with the checking code as it is; in what both read, which is the pins, mapping.py and the answers to the leads"""

import collections
import contextlib
import json
import os
import re
import shutil
import struct

import inventory
import mapping
import notices
import package
import pins
import scan
import sources
import verify
from common import Refused, require, sha256_bytes, sha256_file, write_text


MissingWord = collections.namedtuple("MissingWord", "path phrase")


def check_reason(name, reason, error):
    if isinstance(reason, MissingWord):
        matches = isinstance(error, verify.MissingWords) and reason.path == error.path and reason.phrase in error.words
    else:
        matches = reason in str(error)
    require(matches, "control %r was refused for another reason: %s" % (name, error))


def patch(path, change):
    with open(path, "rb") as f:
        data = bytearray(f.read())
    change(data)
    with open(path, "wb") as f:
        f.write(data)


def other_cpu(data):
    if data[:4] == b"\x7fELF":
        data[18:20] = struct.pack("<H", {183: 62, 62: 183}[struct.unpack_from("<H", data, 18)[0]])
    else:
        data[4:8] = struct.pack("<I", {0x0100000C: 0x01000007, 0x01000007: 0x0100000C}[struct.unpack_from("<I", data, 4)[0]])


def with_loader(data):
    start, = struct.unpack_from("<Q", data, 32)
    size, number = struct.unpack_from("<2H", data, 54)
    spare = [i for i in range(number) if struct.unpack_from("<I", data, start + i * size)[0] != 1][0]
    data[start + spare * size:start + spare * size + 4] = struct.pack("<I", 3)


def load_commands(data):
    at, number = 32, struct.unpack_from("<I", data, 16)[0]
    for _ in range(number):
        command, size = struct.unpack_from("<2I", data, at)
        yield command, at, size
        at += size


def other_library(data):
    at, size = next((a, s) for c, a, s in load_commands(data) if c == 0xC)
    name = at + struct.unpack_from("<I", data, at + 8)[0]
    data[name:at + size] = b"/opt/x.dylib".ljust(at + size - name, b"\0")


def newer_macos(data):
    at = next(a for c, a, _s in load_commands(data) if c == 0x32)
    data[at + 12:at + 16] = struct.pack("<I", 26 << 16)


def deferred_symbol(data):
    """One symbol that a system library provides becomes one that is looked for in use, as a library left out of the link does."""
    at = next(a for c, a, _s in load_commands(data) if c == 0x2)
    symbols, number = struct.unpack_from("<2I", data, at + 8)
    entry = next(symbols + 16 * i for i in range(number) if data[symbols + 16 * i + 4] & 0xEE == 0)
    data[entry + 7] = 0xFE


def append(text):
    return lambda data: data.extend(text)


def planted(target):
    """(name, change of a tree, what the refusal says)"""
    program, launcher = verify.PROGRAM, verify.LAUNCHER
    at = lambda place, change: lambda tree: patch(os.path.join(tree, place), change)
    remove = lambda place: lambda tree: os.remove(os.path.join(tree, place))
    lic = "licenses/"

    def row(change):
        def apply(tree):
            path = os.path.join(tree, lic + "COMPONENTS.tsv")
            with open(path, encoding="utf-8") as f:
                lines = f.read().splitlines()
            write_text(path, "\n".join(change(lines)) + "\n")
        return apply

    def info(key, value, **tools):
        def apply(tree):
            path = os.path.join(tree, lic + "BUILD-INFO.json")
            with open(path, encoding="utf-8") as f:
                held = json.load(f)
            held[key] = dict(held[key], **tools) if tools else value
            write_text(path, json.dumps(held))
        return apply

    def another_version(tree):
        """Never the version of this release, whichever that is."""
        with open(os.path.join(tree, lic + "BUILD-INFO.json"), encoding="utf-8") as f:
            info("version", "0." + json.load(f)["version"])(tree)

    def unsigned_change(tree):
        patch(os.path.join(tree, program), append(b"\0"))
        path = os.path.join(tree, lic + "BUILD-INFO.json")
        with open(path, encoding="utf-8") as f:
            held = json.load(f)
        held["sha256"][program] = sha256_file(os.path.join(tree, program))
        write_text(path, json.dumps(held))

    def link(tree):
        os.remove(os.path.join(tree, launcher))
        os.symlink("../" + program, os.path.join(tree, launcher))

    def strike(path, old, new=b""):
        def edit(data):
            require(old in data, "control has no witness in " + path)
            data[:] = data.replace(old, new, 1)
        return at(lic + "works/" + path, edit)

    def unknown_member(part):
        def apply(tree):
            path = os.path.join(tree, lic + "BUILD-INFO.json")
            held = json.loads(verify.read_text(path))
            members = held["native_objects"][part]["musl"]
            members.append("unreviewed.lo")
            members.sort()
            write_text(path, json.dumps(held))
        return apply

    def unreviewed_build(tree):
        path = os.path.join(tree, lic + "BUILD-INFO.json")
        held = json.loads(verify.read_text(path))
        held["tools"]["alpine-packages"]["musl"] = "1.2.5-r25"
        write_text(path, json.dumps(held))

    package = "%s%s-%s" % (lic + "sources/packages/", "tls", "2.1.8.tar.gz")
    faults = [
        ("FARSH missing beside intact xxHash", remove(lic + "works/FARSH/LICENSE"), "works/FARSH/LICENSE is not there"),
        ("wrong year in GHC's copied fs header", strike("ghc-utils-fs/fs.h.txt", b"2018-2019", b"2018"), "works/ghc-utils-fs/fs.h.txt is not the text"),
        ("no program", remove(program), "missing from the archive: " + program),
        ("no launcher", remove(launcher), "missing from the archive: " + launcher),
        ("no certificates", remove(verify.BUNDLE), "missing from the archive: " + verify.BUNDLE),
        ("a link in place of the launcher", link, launcher + " is neither a file nor a directory"),
        ("a file nobody expects", lambda t: write_text(os.path.join(t, "bin/helper"), "x"), "not expected in the archive: bin/helper"),
        ("a program that cannot be started", lambda t: os.chmod(os.path.join(t, program), 0o644), "wrong permissions: " + program),
        ("a program for the other CPU", at(program, other_cpu), program + " is for "),
        ("a launcher for the other CPU", at(launcher, other_cpu), launcher + " is for "),
        ("a cut program", at(program, lambda d: d.__delitem__(slice(40, None))), "is cut short or broken"),
        ("a script in place of the program", lambda t: write_text(os.path.join(t, program), "#!/bin/sh\n") or os.chmod(os.path.join(t, program), 0o755), "is no executable for"),
        ("a path of a package manager", at(program, append(b"/nix/store/abc")), program + " names a place of a build machine: /nix/store/"),
        ("a path of a home directory", at(launcher, append(b"/Users/someone")), launcher + " names a place of a build machine: /Users/"),
        ("other certificates", at(verify.BUNDLE, append(b"\n")), "the certificates are not the pinned ones"),
        ("no licence text of a package", lambda t: shutil.rmtree(os.path.join(t, lic + "haskell/tls-2.1.8")), "haskell/tls-2.1.8/LICENSE is not there"),
        ("no licence text of one of GHC's libraries", lambda t: shutil.rmtree(os.path.join(t, lic + "ghc/base-4.20.2.0")), "ghc/base-4.20.2.0/LICENSE is not there"),
        ("another licence text of one of GHC's libraries", at(lic + "ghc/base-4.20.2.0/LICENSE", append(b"x")), "ghc/base-4.20.2.0/LICENSE is not the text of its source"),
        ("an empty licence text", at(lic + "works/xxHash/LICENSE", lambda d: d.clear()), "works/xxHash/LICENSE is not the text of its source"),
        ("another licence text", at(lic + "works/xxHash/LICENSE", append(b"x")), "works/xxHash/LICENSE is not the text of its source"),
        ("no licence texts of GMP", lambda t: shutil.rmtree(os.path.join(t, lic + "gmp")), "gmp/AUTHORS is not there"),
        ("one licence text of GMP less", remove(lic + "gmp/COPYING.LESSERv3"), "gmp/COPYING.LESSERv3 is not there"),
        ("one generator's licence less", remove(lic + "haskell/alex-3.5.4.2/LICENSE"), "haskell/alex-3.5.4.2/LICENSE is not there"),
        ("no notices from a source", remove(lic + "haskell/crypton-1.0.6/NOTICES-IN-SOURCE.txt"), "haskell/crypton-1.0.6/NOTICES-IN-SOURCE.txt does not name"),
        ("an empty notice", at(lic + "NOTICE.md", lambda d: d.clear()), MissingWord("NOTICE.md", "except for the parser generators alex, happy and happy-lib")),
        ("a text that nobody expects", lambda t: write_text(os.path.join(t, lic + "works/xxHash/MORE"), "x"), "works/xxHash/MORE is there, and no component has it"),
        ("a component not listed", row(lambda l: [x for x in l if not x.startswith("gmp\t")]), "COMPONENTS.tsv has no gmp 6.3.0"),
        ("another licence listed", row(lambda l: [re.sub(r"LGPL-3\.0\S*", "MIT", x) for x in l]), "COMPONENTS.tsv says 'MIT or GPL-2.0-or-later' of gmp 6.3.0 for the licence"),
        ("another version listed", row(lambda l: [x.replace("tls\t2.1.8", "tls\t2.1.7") for x in l]), "COMPONENTS.tsv has no tls 2.1.8"),
        ("empty release scripts", at(lic + "sources/release-scripts.tar.gz", lambda d: d.clear()), "the release scripts are not those of"),
        ("release scripts of something else", lambda t: shutil.copy(os.path.join(t, lic + "sources/nokori-meter-source.tar.gz"), os.path.join(t, lic + "sources/release-scripts.tar.gz")), "the release scripts are not those of"),
        ("no source of GMP", remove(lic + "sources/" + pins.GMP_SOURCE), "missing from the archive: licenses/sources/" + pins.GMP_SOURCE),
        ("another source of GMP", at(lic + "sources/" + pins.GMP_SOURCE, append(b"x")), "the source of GMP is not the pinned one"),
        ("no relinking instructions", remove(lic + "RELINKING.md"), "required, and not there: licenses/RELINKING.md"),
        ("no source of a package", remove(package), "missing from the archive: " + package),
        ("another source of a package", at(package, append(b"x")), "the source tls-2.1.8.tar.gz is not the locked one"),
        ("another source of nokori", lambda t: shutil.copy(os.path.join(t, lic + "sources/release-scripts.tar.gz"), os.path.join(t, lic + "sources/nokori-meter-source.tar.gz")), "the source of nokori is not that of"),
        ("another version", another_version, "BUILD-INFO.json is about another build: version is '0."),
        ("another commit", info("source_sha", "0" * 40), "BUILD-INFO.json is about another build: source_sha is"),
        ("nothing about what built it", info("tools", {}), "the record of the tools is not whole"),
        ("another compiler", info("tools", None, ghc="GHC, version 9.10.2"), "another GHC: GHC, version 9.10.2"),
        ("a program changed after the build", at(program, append(b"\0")), program + " is not the file that was built"),
    ]
    if target.startswith("linux-"):
        for path in ("src/prep_cif.c", "src/aarch64/sysv.S", "src/x86/ffiw64.c", "src/x86/unix64.S", "include/tramp.h", "src/aarch64/internal.h"):
            text = "works/libffi/" + path + ".txt"
            faults.append(("libffi without " + path, remove(lic + text), text + " is not there"))
        for name, old in (("TRE attribution", b"2001-2009 Ville Laurikari"), ("TRE condition", b"    2. Redistributions in binary form"),
                          ("TRE disclaimer", b"THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDER"),
                          ("Sun preservation clause", b"provided that this notice"), ("Arm year", b"2012-2020, Arm Limited")):
            faults.append(("missing " + name, strike("musl/NOTICES.txt", old), "works/musl/NOTICES.txt is not the text"))
        faults += [
            ("only the aggregate musl licence", remove(lic + "works/musl/NOTICES.txt"), "works/musl/NOTICES.txt is not there"),
            ("no compiled-combination permission", strike("gcc-soft-fp/soft-fp.h.txt", b"permission to link"), "works/gcc-soft-fp/soft-fp.h.txt is not the text"),
            ("wrong LGPL for arithmetic routines", strike("gcc-soft-fp/COPYING.LIB", b"Version 2.1", b"Version 3.0"), "works/gcc-soft-fp/COPYING.LIB is not the text"),
            ("another Alpine revision", unreviewed_build, "Alpine's musl is 1.2.5-r25"),
            ("unreviewed launcher input", unknown_member("launcher"), "unmapped native member of musl in launcher: unreviewed.lo"),
            ("unreviewed program input", unknown_member("nokori"), "unmapped native member of musl in nokori: unreviewed.lo")]
        if target == "linux-arm64":
            faults.append(("runtime exception assigned to compiler configuration",
                           row(lambda rows: [x.replace("GPL-3.0-or-later", "GPL-3.0-or-later WITH GCC-exception-3.1") if x.startswith("gcc-config\t") else x for x in rows]),
                           "of gcc-config 15.2.0 for the licence"))
        faults.append(("a program that needs a loader", at(program, with_loader), program + " needs a loader or shared libraries"))
    else:
        faults += [("a library that macOS does not have", at(program, other_library), program + " needs a library that macOS does not have: /opt/x.dylib"),
                   ("a program for a newer macOS", at(program, newer_macos), program + " is built for macOS 26.0"),
                   ("code left out of the link", at(program, deferred_symbol), program + " lacks code that it needs"),
                   ("a change after signing", unsigned_change, "the signature of %s does not fit it" % program)]
    return faults


@contextlib.contextmanager
def changed(module, name, value):
    """Data that the writing and the checking code share, changed for a while."""
    held = getattr(module, name)
    require(held != value, "a control changes nothing in %s" % name)
    setattr(module, name, value)
    try:
        yield
    finally:
        setattr(module, name, held)


class Producer(inventory.Upstream):
    """Code that writes the notices with a fault of its own: it is given other files of one component than the source has."""

    def __init__(self, good, name, change):
        super().__init__(good.fetched, good.packages, good.gmp)
        self.held, self.name, self.change = good.held, name, change

    def component(self, name, version, ghc):
        files = super().component(name, version, ghc)
        return self.change(files) if name == self.name else files


SUFFIXES = ("publicsuffixlist", "public-suffix-list")


def notice_faults(target):
    """(name, how, what the refusal says). `how` gets the Notices of the good archive and a copy of its tree, plants the
    fault and runs the check that has to see it."""
    lic = "licenses/"

    def in_archive(change):
        def run(good, tree):
            change(good, tree)
            good.check(tree)
        return run

    def put(place, content):
        """Another content for a file; it has to be another one."""
        def change(good, tree):
            path = os.path.join(tree, lic, place)
            with open(path, "rb") as f:
                before = f.read()
            after = content(good, before)
            require(after != before, "a control changes nothing in %s" % place)
            with open(path, "wb") as f:
                f.write(after)
        return in_archive(change)

    def only_made_again(place, content):
        """Another content that the notice check has to accept, so that only making the notices again can see it."""
        def run(good, tree):
            put(place, content)(good, tree)
            good.made_again(tree)
        return run

    def one_line_less(path):
        """Without a line of an extract that names no holder and begins a comment of PATH: what is left still stands there."""
        def change(good, data):
            begin = data.index(notices.MARK.encode() + path.encode() + b"\n")
            while data[begin:].startswith(notices.MARK.encode()):
                begin = data.index(b"\n", begin) + 1
            end = data.index(b"\n", begin) + 1
            require(notices.statements(data[begin:end]) is None, "the first line of the comment in %s names a holder" % path)
            return data[:begin] + data[end:]
        return change

    def lines_lost(name, path):
        """The code that writes does not see the holders in one file of a component."""
        def lose(files):
            return dict(files, **{path: inventory.HOLDER.sub("x", files[path].decode("utf-8", "replace")).encode("utf-8")})
        return by_producer(name, lose)

    gone = lambda place: in_archive(lambda good, tree: os.remove(os.path.join(tree, lic, place)))
    lines = lambda keep: lambda good, data: b"".join(l for l in data.splitlines(True) if keep(l))

    def by_producer(name, change):
        """The whole of licenses/ from code with a fault, checked by the code as it is."""
        def run(good, tree):
            with_fault = Producer(package.upstream(inventory.Upstream, good.fetched, good.base), name, change)
            made = good.make(with_fault)
            require(made != good.made, "a control changes nothing in what is written")
            for path in set(good.made) - set(made):
                os.remove(os.path.join(tree, lic, path))
            for path, data in made.items():
                with open(os.path.join(tree, lic, path), "wb") as f:
                    f.write(data)
            good.check(tree)
        return run

    def compilers(files):
        return dict(files, LICENSE=COMPILER[0])

    def extract_less(good, data):
        """Without the first part of an extract and the names of its files."""
        parts = data.decode("utf-8").split("\n\n" + notices.MARK)
        return (notices.MARK + ("\n\n" + notices.MARK).join(parts[1:])).encode("utf-8")

    def without_row(name):
        def run(good, _tree):
            with changed(mapping, "WORKS", tuple(w for w in mapping.WORKS if w.name != name)):
                scan.check_answers(good.leads)
        return run

    def without_row_and_answer(name):
        def run(good, _tree):
            answers = scan.parse_dispositions(verify.read_text(scan.DISPOSITIONS))[1]
            fewer = [a for a in answers if a.answer != "work:" + name]
            require(len(fewer) < len(answers), "a control changes nothing in the answers")
            with changed(mapping, "WORKS", tuple(w for w in mapping.WORKS if w.name != name)):
                scan.check_answers(good.leads, fewer)
        return run

    def read_again(good, fetched):
        notices.expect(package.upstream(sources.Sources, fetched, good.base), good.target, good.given[1], good.given[2])

    def evidence(key, content, pin=None, blob=None):
        """Another file in the place of an upstream source, with its pin as it is or changed as well."""
        def run(good, tree):
            other, source = os.path.join(tree, "evidence"), pins.NOTICE_SOURCES[key]
            os.mkdir(other)
            for s in pins.NOTICE_SOURCES.values():
                os.symlink(os.path.join(os.path.abspath(good.fetched), s.file), os.path.join(other, s.file))
            data = content(good.evidence.raw(key))
            require(data != good.evidence.raw(key), "a control changes nothing in %s" % key)
            os.remove(os.path.join(other, source.file))
            with open(os.path.join(other, source.file), "wb") as f:
                f.write(data)
            pinned = source._replace(sha256=sha256_bytes(data) if pin else source.sha256, blob=sources.git_blob(data) if blob else source.blob)
            if pinned == source:
                read_again(good, other)
            else:
                with changed(pins, "NOTICE_SOURCES", dict(pins.NOTICE_SOURCES, **{key: pinned})):
                    read_again(good, other)
        return run

    def text_and_pin(good, tree):
        """A text in the archive and every checksum of it that this repository records are changed together. The upstream
        address still gives the upstream file."""
        path = os.path.join(tree, lic, "works/decaf/LICENSE.txt")
        patch(path, append(b"changed\n"))
        source = pins.NOTICE_SOURCES["decaf-LICENSE"]
        with open(path, "rb") as f:
            data = f.read()
        with changed(pins, "NOTICE_SOURCES", dict(pins.NOTICE_SOURCES, **{"decaf-LICENSE": source._replace(sha256=sha256_bytes(data), blob=sources.git_blob(data))})):
            read_again(good, good.fetched)

    def no_farsh(good, tree):
        # The writer and the ordinary table check share WORKS. Remove both the row and its
        # corresponding output. The independent reading must still ask for the original work.
        with changed(mapping, "WORKS", tuple(w for w in mapping.WORKS if w.name != "FARSH")):
            fewer = good.make(package.upstream(inventory.Upstream, good.fetched, good.base))
            require(set(good.made) - set(fewer) == {"works/FARSH/LICENSE"}, "wrong producer omission")
            os.remove(os.path.join(tree, lic, "works/FARSH/LICENSE"))
            with open(os.path.join(tree, lic, "COMPONENTS.tsv"), "wb") as f:
                f.write(fewer["COMPONENTS.tsv"])
            read_again(good, good.fetched)

    def library_under_compiler(good, _tree):
        with changed(mapping, "WITHOUT_TEXT", dict(mapping.WITHOUT_TEXT, bytestring=("ghc:LICENSE", "a wrong row"))):
            read_again(good, good.fetched)

    bytestring, suffixes = "ghc/bytestring-0.12.2.0/LICENSE", "works/publicsuffixlist/LICENSE"
    listed = "sources/" + mapping.SUFFIX_LIST[0]
    faults = [
        ("FARSH omitted from both mapping and output", no_farsh, "missing or wrong native component FARSH"),
        ("altered FARSH source pin", evidence("FARSH", lambda d: d + b"x", pin=True), "the source FARSH is not the file of its commit"),
        ("the compiler's licence for bytestring", put(bytestring, lambda good, _data: COMPILER[0]), bytestring + " is not the text of its source: it is the licence of the compiler"),
        ("the compiler's licence for bytestring, by the code that writes", by_producer("bytestring", compilers), bytestring + " is not the text of its source: it is the licence of the compiler"),
        ("another edition of the compiler's licence for the runtime system", put("ghc/rts-1.0.2/LICENSE", lambda good, _data: good.evidence.text("ghc:libraries/ghc-bignum/LICENSE")), "ghc/rts-1.0.2/LICENSE is not the text of its source"),
        ("no licence of bytestring", gone(bytestring), bytestring + " is not there"),
        ("one byte of bytestring's licence", put(bytestring, lambda good, data: data[:-2] + b"!" + data[-1:]), bytestring + " is not the text of its source"),
        ("another package's licence for publicsuffixlist", put(suffixes, lambda good, _data: good.evidence.text("file-embed:LICENSE")), suffixes + " is not the text of its source"),
        ("no licence of publicsuffixlist", gone(suffixes), suffixes + " is not there"),
        ("one byte of publicsuffixlist's licence", put(suffixes, lambda good, data: data[:-2] + b"!" + data[-1:]), suffixes + " is not the text of its source")]
    for name in SUFFIXES:
        faults += [
            ("no row of %s in the mapping, but an answer" % name, without_row(name), "names the work %s, which has no row" % name),
            ("no row and no answer of %s" % name, without_row_and_answer(name), {"publicsuffixlist": "publicsuffixlist/ (dirs) has no answer", "public-suffix-list": "DataStructure.hs (data) has no answer"}[name]),
            ("no row of %s in the archive" % name, put("COMPONENTS.tsv", lines(lambda l, n=name.encode(): not l.startswith(n + b"\t"))), "the program has the table of public suffixes inside, and COMPONENTS.tsv has no " + name)]
    for w in mapping.WORKS:
        if w.place and w.on in ("all", target.split("-")[0], target):
            faults.append(("no row of %s in the archive" % w.name, put("COMPONENTS.tsv", lines(lambda l, n=w.name.encode(): not l.startswith(n + b"\t"))), "COMPONENTS.tsv has no " + w.name))
    return faults + [
        ("another word about the tutorial's AES", put("COMPONENTS.tsv", lambda good, data: data.replace(b"no licence stated by the origin; ", b"", 1)), "for the licence; its source gives 'no licence stated by the origin"),
        ("no source of the suffix list", gone(listed), listed + " is not there"),
        ("no notice of the suffix list", put("NOTICE.md", lambda good, data: re.sub(rb"(?s)## The Public Suffix List.*?(?=## )", b"", data)),
         MissingWord("NOTICE.md", "contains Mozilla's Public Suffix List, under the Mozilla Public License 2.0")),
        ("no licence of the suffix list", gone("works/public-suffix-list/LICENSE"), "works/public-suffix-list/LICENSE is not there"),
        ("one part less of the runtime system's extract", put("ghc/rts-1.0.2/NOTICES-IN-SOURCE.txt", extract_less), "ghc/rts-1.0.2/NOTICES-IN-SOURCE.txt does not name"),
        ("made-up words in an extract", put("ghc/rts-1.0.2/NOTICES-IN-SOURCE.txt", lambda good, data: data.replace(b"The GHC Team", b"The GHC Crew", 1)), "ghc/rts-1.0.2/NOTICES-IN-SOURCE.txt has words that do not stand in"),
        ("a file's holders not seen, by the code that writes", lines_lost("rts", "Capability.c"), "ghc/rts-1.0.2/NOTICES-IN-SOURCE.txt does not name 1 files of its source that name a holder: Capability.c"),
        ("other words about what a component is", only_made_again("COMPONENTS.tsv", lambda good, data: data.replace(b"\tarithmetic on large numbers", b"\tarithmetic", 1)), "not what the verified sources give: licenses/COMPONENTS.tsv"),
        ("a sentence more in the notice", only_made_again("NOTICE.md", lambda good, data: data + b"\nNothing else is asked of you.\n"), "not what the verified sources give: licenses/NOTICE.md"),
        ("one line less in an extract", only_made_again("ghc/rts-1.0.2/NOTICES-IN-SOURCE.txt", one_line_less("Capability.c")), "not what the verified sources give: licenses/ghc/rts-1.0.2/NOTICES-IN-SOURCE.txt"),
        ("one file type not searched, by the code that writes", by_producer("rts", lambda files: {f: d for f, d in files.items() if not f.endswith(".cmm")}), "ghc/rts-1.0.2/NOTICES-IN-SOURCE.txt does not name"),
        ("an upstream source changed under its pin", evidence("publicsuffixlist-LICENSE", lambda d: d + b"\n"), "the source publicsuffixlist-LICENSE is not the pinned one"),
        ("GHC's source changed under its pin", evidence("ghc", lambda d: d[:-1] + b"\1"), "the source ghc is not the pinned one"),
        ("an upstream source and its checksum changed", evidence("MPL-2.0", lambda d: d + b"\n", pin=True), "the source MPL-2.0 is not the file of its commit"),
        ("a licence text and its pin changed together", text_and_pin, "the source decaf-LICENSE is not the pinned one"),
        ("a row that puts bytestring under the compiler's licence", library_under_compiler, "ghc/bytestring-0.12.2.0 has a licence file of its own, and mapping.py names another"),
        ("another suffix list with its pin", evidence("effective_tld_names.dat", lambda d: d.replace(b"\ncom.ac\n", b"\n", 1), pin=True, blob=True), "does not give the table that is compiled into http-client"),
    ]


# The compiler's licence, set by run_notice_faults from the checked source.
COMPILER = [b""]


def run_notice_faults(good, scratch, expected):
    """The notice check accepts the good tree and refuses each fault with its own reason."""
    COMPILER[0] = expected.evidence.text("ghc:LICENSE")
    expected.check(good)
    for name, how, reason in notice_faults(expected.target):
        tree = os.path.join(scratch, "tree")
        shutil.rmtree(tree, ignore_errors=True)
        shutil.copytree(good, tree, symlinks=True)
        try:
            how(expected, tree)
        except Refused as e:
            check_reason(name, reason, e)
        else:
            raise Refused("control %r was accepted" % name)
    expected.check(good)


def forgotten(target):
    """Obligations that the producer of the notices forgets: it neither writes nor expects them. (name, path)"""
    paths = sorted(verify.required(target))
    return [("forgotten by the producer: " + p, p) for p in paths]


def names(target):
    return [n for n, _change, _reason in planted(target)] + [n for n, _how, _reason in notice_faults(target)] + [n for n, _path in forgotten(target)]


def run_forgotten(good, scratch, target):
    """The notices are made and compared by a producer that has lost one of them; verify.check_required still finds it."""
    tree = os.path.join(scratch, "forgotten")
    shutil.copytree(good, tree)
    for name, path in forgotten(target):
        file = os.path.join(tree, "licenses", path)
        with open(file, "rb") as f:
            held = f.read()
        os.remove(file)
        try:
            verify.check_required(tree, target)
        except Refused as e:
            require("required, and not there: licenses/" + path in str(e), "control %r was refused for another reason: %s" % (name, e))
        else:
            raise Refused("control %r was accepted" % name)
        with open(file, "wb") as f:
            f.write(held)
    verify.check_required(tree, target)
    shutil.rmtree(tree)


def run_controls(good, scratch, target, check, expected):
    """`check` accepts the good tree and refuses every planted fault with its reason. Returns the names."""
    check(good)
    done = []
    for name, change, reason in planted(target):
        tree = os.path.join(scratch, "tree")
        shutil.rmtree(tree, ignore_errors=True)
        shutil.copytree(good, tree, symlinks=True)
        change(tree)
        try:
            check(tree)
        except Refused as e:
            check_reason(name, reason, e)
        else:
            raise Refused("control %r was accepted" % name)
        done.append(name)
    run_notice_faults(good, scratch, expected)
    done += [n for n, _how, _reason in notice_faults(target)]
    shutil.rmtree(os.path.join(scratch, "tree"), ignore_errors=True)
    run_forgotten(good, scratch, target)
    done += [n for n, _path in forgotten(target)]
    require(len(done) == len(set(done)) and done == names(target), "the controls did not run")
    return done
