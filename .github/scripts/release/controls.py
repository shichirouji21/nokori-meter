"""Faults planted in copies of a real, good archive tree. Each must be refused, and for its own reason: a check
that is not seen to refuse shows nothing when it is silent."""

import json
import os
import re
import shutil
import struct

import pins
import verify
from common import Refused, require, sha256_file, write_text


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

    package = "%s%s-%s" % (lic + "sources/packages/", "tls", "2.1.8.tar.gz")
    faults = [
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
        ("no licence text of a package", lambda t: shutil.rmtree(os.path.join(t, lic + "haskell/tls-2.1.8")), "missing from the archive: licenses/haskell/tls-2.1.8/LICENSE"),
        ("no licence text of one of GHC's libraries", lambda t: shutil.rmtree(os.path.join(t, lic + "ghc/base-4.20.2.0")), "missing from the archive: licenses/ghc/base-4.20.2.0/LICENSE"),
        ("another licence text of one of GHC's libraries", at(lic + "ghc/base-4.20.2.0/LICENSE", append(b"x")), "the licence text of GHC's library base-4.20.2.0 is another one"),
        ("an empty licence text", at(lic + "works/xxHash/LICENSE", lambda d: d.clear()), "not what the verified sources give: licenses/works/xxHash/LICENSE"),
        ("another licence text", at(lic + "works/xxHash/LICENSE", append(b"x")), "not what the verified sources give: licenses/works/xxHash/LICENSE"),
        ("no licence texts of GMP", lambda t: shutil.rmtree(os.path.join(t, lic + "gmp")), "missing from the archive: licenses/gmp/AUTHORS"),
        ("one licence text of GMP less", remove(lic + "gmp/COPYING.LESSERv3"), "missing from the archive: licenses/gmp/COPYING.LESSERv3"),
        ("one generator's licence less", remove(lic + "haskell/toml-parser-templates/LICENSE-alex"), "missing from the archive: licenses/haskell/toml-parser-templates/LICENSE-alex"),
        ("no notices from a source", remove(lic + "haskell/crypton-1.0.6/NOTICES-IN-SOURCE.txt"), "missing from the archive: licenses/haskell/crypton-1.0.6/NOTICES-IN-SOURCE.txt"),
        ("an empty notice", at(lic + "NOTICE.md", lambda d: d.clear()), "not what the verified sources give: licenses/NOTICE.md"),
        ("a text that nobody expects", lambda t: write_text(os.path.join(t, lic + "works/xxHash/MORE"), "x"), "not expected in the archive: licenses/works/xxHash/MORE"),
        ("a component not listed", row(lambda l: [x for x in l if not x.startswith("gmp\t")]), "not what the verified sources give: licenses/COMPONENTS.tsv"),
        ("another licence listed", row(lambda l: [re.sub(r"LGPL-3\.0\S*", "MIT", x) for x in l]), "not what the verified sources give: licenses/COMPONENTS.tsv"),
        ("another version listed", row(lambda l: [x.replace("tls\t2.1.8", "tls\t2.1.7") for x in l]), "not what the verified sources give: licenses/COMPONENTS.tsv"),
        ("empty release scripts", at(lic + "sources/release-scripts.tar.gz", lambda d: d.clear()), "the release scripts are not those of"),
        ("release scripts of something else", lambda t: shutil.copy(os.path.join(t, lic + "sources/nokori-meter-source.tar.gz"), os.path.join(t, lic + "sources/release-scripts.tar.gz")), "the release scripts are not those of"),
        ("no source of GMP", remove(lic + "sources/" + pins.GMP_SOURCE), "missing from the archive: licenses/sources/" + pins.GMP_SOURCE),
        ("another source of GMP", at(lic + "sources/" + pins.GMP_SOURCE, append(b"x")), "the source of GMP is not the pinned one"),
        ("no relinking instructions", remove(lic + "RELINKING.md"), "missing from the archive: licenses/RELINKING.md"),
        ("no source of a package", remove(package), "missing from the archive: " + package),
        ("another source of a package", at(package, append(b"x")), "the source tls-2.1.8.tar.gz is not the locked one"),
        ("another source of nokori", lambda t: shutil.copy(os.path.join(t, lic + "sources/release-scripts.tar.gz"), os.path.join(t, lic + "sources/nokori-meter-source.tar.gz")), "the source of nokori is not that of"),
        ("another version", info("version", "1.0.1"), "BUILD-INFO.json is about another build: version is '1.0.1'"),
        ("another commit", info("source_sha", "0" * 40), "BUILD-INFO.json is about another build: source_sha is"),
        ("nothing about what built it", info("tools", {}), "the record of the tools is not whole"),
        ("another compiler", info("tools", None, ghc="GHC, version 9.10.2"), "another GHC: GHC, version 9.10.2"),
        ("a program changed after the build", at(program, append(b"\0")), program + " is not the file that was built"),
    ]
    if target.startswith("linux-"):
        faults.append(("a program that needs a loader", at(program, with_loader), program + " needs a loader or shared libraries"))
    else:
        faults += [("a library that macOS does not have", at(program, other_library), program + " needs a library that macOS does not have: /opt/x.dylib"),
                   ("a program for a newer macOS", at(program, newer_macos), program + " is built for macOS 26.0"),
                   ("code left out of the link", at(program, deferred_symbol), program + " lacks code that it needs"),
                   ("a change after signing", unsigned_change, "the signature of %s does not fit it" % program)]
    return faults


def forgotten(target):
    """Obligations that the producer of the notices forgets: it neither writes nor expects them. (name, path)"""
    paths = sorted(dict(verify.REQUIRED, **(verify.REQUIRED_ON_LINUX if target.startswith("linux-") else {})))
    return [("forgotten by the producer: " + p, p) for p in paths]


def names(target):
    return [n for n, _change, _reason in planted(target)] + [n for n, _path in forgotten(target)]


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


def run_controls(good, scratch, target, check):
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
            require(reason in str(e), "control %r was refused for another reason: %s" % (name, e))
        else:
            raise Refused("control %r was accepted" % name)
        done.append(name)
    shutil.rmtree(os.path.join(scratch, "tree"), ignore_errors=True)
    run_forgotten(good, scratch, target)
    done += [n for n, _path in forgotten(target)]
    require(len(done) == len(set(done)) and done == names(target), "the controls did not run")
    return done
