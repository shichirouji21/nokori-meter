"""Guards on which the licences or the published files depend, each seen refusing. The faults that check.py plants in every
real archive are not repeated here."""

import contextlib
import io
import os
import struct
import subprocess
import tempfile
import unittest
from unittest import mock

import binary
import build
import check
import collect
import controls
import inventory
import mapping
import notices
import package
import pins
import runtime
import scan
from common import TARGETS, Refused, sha256_bytes, write_text
from test_collect import TOOLS


class Case(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.dir = os.path.realpath(held.name)

    def refused(self, words, call, *args):
        with self.assertRaises(Refused) as e, contextlib.redirect_stdout(io.StringIO()):
            call(*args)
        self.assertIn(words, str(e.exception))


class EmbeddedGmp(Case):
    """GHC's own library must not bring a GMP of its own: then the one that is shipped with its source is not the one inside."""

    OWN = sorted(build.BIGNUM_OWN)

    def leave(self, target, before, after=None, archives=1):
        held = [list(before)]
        for n in range(archives):
            write_text(os.path.join(self.dir, "ghc/lib/x/libHSghc-bignum-1.3-ab%d.a" % n), "")
        called = []

        def run(argv, **_how):
            called.append(argv[:2])
            if argv[:2] == ["ar", "d"]:
                held[0] = [m for m in held[0] if m not in argv[3:]] if after is None else after
            return "\n".join(["__.SYMDEF"] + held[0]) if argv[:2] == ["ar", "t"] else ""
        with mock.patch.object(build, "run", run):
            build.Build(target, self.dir, self.dir).without_embedded_gmp()
        return called

    def test_it_is_taken_out_on_macos_and_only_there(self):
        self.assertIn(["ar", "d"], self.leave("macos-arm64", self.OWN + ["add_n.o", "mul.o"]))
        for target in TARGETS:
            self.assertEqual(self.leave(target, self.OWN), [["ar", "t"], ["ar", "t"]])
        self.refused("holds more than its own objects", self.leave, "linux-x64", self.OWN + ["add_n.o"])

    def test_what_is_not_as_it_was_read_ends_the_build(self):
        self.refused("is not the one that was read", self.leave, "macos-arm64", self.OWN[1:])
        self.refused("is not the one that was read", self.leave, "macos-arm64", self.OWN + self.OWN[:1])
        self.refused("GMP's objects are still in", self.leave, "macos-arm64", self.OWN + ["mul.o"], self.OWN + ["mul.o"])
        self.refused("2 archives of ghc-bignum", self.leave, "macos-arm64", self.OWN, None, 2)

    def test_the_maps_of_both_programs_are_looked_at_for_it(self):
        out, scratch = os.path.join(self.dir, "out"), os.path.join(self.dir, "scratch")
        os.makedirs(scratch)
        line = "/w/libHSghc-bignum-1.3-ab.a(%s)\n"
        write_text(os.path.join(out, "relinked/nokori"), "a program")
        program = binary.Program("macos", "arm64", (), False, "12.0", (), ())

        def relinked(shipped, again, deferred=()):
            write_text(os.path.join(out, "nokori.map"), "".join(line % m for m in shipped))
            write_text(os.path.join(out, "relinked/nokori.map"), "".join(line % m for m in again))
            with mock.patch.object(runtime, "expect"), mock.patch.object(binary, "read_program", lambda _path: program._replace(deferred=deferred)):
                return check.check_relinked(out, "shipped", mock.Mock(), scratch, "1.0.1")
        good = self.OWN[:2]
        self.assertEqual(relinked(good, good), list(runtime.RELINKED))
        for which, given in (("shipped", (good + ["mul.o"], good)), ("relinked", (good, good + ["mul.o"])), ("shipped", ([], good)), ("relinked", (good, []))):
            with self.subTest(given=given):
                self.refused("the %s program has another GMP from GHC's own library" % which, relinked, *given)
        self.refused("the relinked program lacks code that it needs", relinked, good, good, ("_x",))


class Versions(Case):
    """The licences were read for these versions."""

    def test_other_versions_of_what_is_linked_in_are_refused(self):
        for system, target in (("macos", "macos-arm64"), ("linux", "linux-x64")):
            build.check_tools(TOOLS[system], target)
            self.refused("another GHC", build.check_tools, dict(TOOLS[system], ghc="GHC, version 9.10.30"), target)
            self.refused("another cabal", build.check_tools, dict(TOOLS[system], cabal="cabal-install version 3.16.1.1"), target)
        installed = TOOLS["linux"]["alpine-packages"]
        for name, other in (("musl", "1.2.6-r0"), ("musl", "1.2.5"), ("musl", "1.2.5_git-r1"), ("gcc", "15.2.1-r0"), ("gcc", "16.1.0-r2")):
            with self.subTest(name, other=other):
                self.refused("Alpine's %s is %s; the licence of" % (name, other), build.check_tools, dict(TOOLS["linux"], **{"alpine-packages": dict(installed, **{name: other})}), "linux-arm64")
        for name in ("musl", "libffi-dev"):
            self.refused("the record of Alpine's packages is not whole", build.check_tools, dict(TOOLS["linux"], **{"alpine-packages": {k: v for k, v in installed.items() if k != name}}), "linux-x64")

    def test_a_new_alpine_build_must_have_its_sources_reviewed(self):
        for target in ("linux-arm64", "linux-x64"):
            tools = TOOLS["linux"]
            for package in ("musl", "musl-dev", "gcc", "libgcc"):
                for value in ("1.2.5-r25" if package.startswith("musl") else "15.2.0-r3",
                              None, "", True, -1, 10**80, float("nan"), float("inf"), -float("inf"), b"\xff", [], {}):
                    with self.subTest(target=target, package=package, value=value):
                        changed = dict(tools["alpine-packages"], **{package: value})
                        self.refused("Alpine's " + package, build.check_tools, dict(tools, **{"alpine-packages": changed}), target)

    def test_the_downloads_are_the_pinned_ones_and_no_more(self):
        inputs = [("ghc.tar", (), sha256_bytes(b"ghc")), ("packages/a-1.tar.gz", (), sha256_bytes(b"a"))]
        write_text(os.path.join(self.dir, "ghc.tar"), "ghc")
        write_text(os.path.join(self.dir, "packages/a-1.tar.gz"), "a")
        with mock.patch.object(build, "inputs", lambda *_a: inputs):
            build.check_inputs("linux-x64", self.dir, [])
            write_text(os.path.join(self.dir, "packages/b-1.tar.gz"), "b")
            self.refused("the package directory holds more than the lock: b-1.tar.gz", build.check_inputs, "linux-x64", self.dir, [])
            write_text(os.path.join(self.dir, "ghc.tar"), "another")
            self.refused("not in the downloads with the pinned content: ghc.tar", build.check_inputs, "linux-x64", self.dir, [])


class Readings(Case):
    def test_a_source_that_cannot_be_read_is_no_silent_answer(self):
        self.refused("x has 2 Cabal files", notices.described, {"a.cabal": b"", "a.cabal.in": b""}, "a", "1", "x")
        self.refused("x has 0 Cabal files", notices.described, {"b.cabal": b""}, "a", "1", "x")
        for module in ("nothing = 1\n", 'serializedDataStructure = "a\\SOHb"\n'):
            self.refused("the table in http-client cannot be read", notices.suffix_table, mock.Mock(text=lambda _address, module=module: module.encode()))
        tree = {"rts/rts.cabal": b"", "libraries/a/a.cabal": b"", "libraries/x/a/a.cabal": b""}
        with mock.patch.object(pins, "GHC_LIBRARIES", ("rts-1.0.2", "a-1")):
            self.refused("GHC's source has a twice", scan.library_places, tree)

    def test_a_package_without_a_licence_text_ends_the_packaging(self):
        self.refused("nobody has no licence text", inventory.licence_of, "nobody", {"nobody.cabal": b"license: MIT\n"}, None)

    def test_a_file_that_is_no_map_names_no_components(self):
        for macos, words in ((True, "this is not a map of Apple's linker"), (False, "this is not a map of GNU ld")):
            self.refused(words, inventory.linked_files, "LOAD /x.o\n", macos)
        self.refused("the map names no file", inventory.linked_files, "# Object files:\n[  0] linker synthesized\n# Sections:\n", True)
        self.refused("the map names no file", inventory.linked_files, "Linker script and memory map\n", False)

    def test_the_instructions_for_relinking_have_no_open_place(self):
        with mock.patch.object(package, "read_text", lambda _path: "build with @NOBODY@\n"):
            self.refused("has a name that nothing fills in", package.relinking)

    def test_a_program_that_searches_for_libraries_is_refused(self):
        self.assertNotIn("search", "".join(str(reason) for _n, _c, reason in controls.planted("macos-arm64")))  # no control does it
        import verify
        good = binary.Program("macos", "arm64", ("/usr/lib/libSystem.B.dylib",), False, "12.0", (), ())
        write_text(os.path.join(self.dir, verify.PROGRAM), "x")
        with mock.patch.object(binary, "read_program", lambda _path: good):
            verify.check_program(self.dir, verify.PROGRAM, "macos-arm64")
        with mock.patch.object(binary, "read_program", lambda _path: good._replace(search=("/opt/lib",))):
            self.refused("has library search paths: /opt/lib", verify.check_program, self.dir, verify.PROGRAM, "macos-arm64")


class Executables(Case):
    """What a program is, by its first bytes. A file of another kind is refused before it is compared with its target."""

    def test_other_kinds_of_files(self):
        mach = lambda cpu=0x0100000C, kind=2, commands=b"", count=0: struct.pack("<8I", 0xFEEDFACF, cpu, 0, kind, count, len(commands), 0, 0) + commands
        elf = lambda ident=b"\2\1\1", kind=2, machine=62, segment=1: b"\x7fELF" + ident + b"\0" * 9 + struct.pack("<2HI3QI6H", kind, machine, 1, 0, 64, 0, 0, 64, 56, 1, 0, 0, 0) + struct.pack("<2I6Q", segment, 0, 0, 0, 0, 0, 0, 0)
        self.assertEqual((binary.macho(mach()).cpu, binary.elf(elf()).cpu), ("arm64", "x64"))
        for data, words in ((mach(cpu=7), "for an unknown CPU"), (mach(kind=6), "that is no executable"), (mach(commands=struct.pack("<2I", 1, 4), count=1), "a broken Mach-O file"),
                            (mach(commands=struct.pack("<6I", 0x32, 24, 2, 12 << 16, 0, 0), count=1), "for another system than macOS")):
            with self.subTest(words):
                self.refused(words, binary.macho, data)
        for data, words in ((elf(ident=b"\1\1\1"), "not 64 bit"), (elf(machine=40), "for an unknown CPU"), (elf(kind=1), "that is no executable"), (elf(segment=4), "that loads nothing")):
            with self.subTest(words):
                self.refused(words, binary.elf, data)


class Origin(Case):
    """An archive is made from exactly the commit that it names."""

    def test_the_checkout_is_the_commit_and_nothing_else(self):
        git = lambda *argv: subprocess.run(["git", "-C", self.dir, "-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false", *argv], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.decode().strip()
        git("init", "-q")
        write_text(os.path.join(self.dir, "a"), "a")
        git("add", "a")
        git("commit", "-q", "-m", "a")
        head = git("rev-parse", "HEAD")
        package.check_source(self.dir, head)
        self.refused("not a full commit", package.check_source, self.dir, head[:12])
        self.refused("the checkout is at " + head, package.check_source, self.dir, "0" * 40)
        self.refused("git archive ended with status", package.git_archive, self.dir, "0" * 40, "x")
        write_text(os.path.join(self.dir, "b"), "b")
        self.refused("the checkout is not clean", package.check_source, self.dir, head)

    def test_the_version_is_one_number(self):
        for text, good in (("version: 1.0.1\n", True), ("", False), ("version: 1.0\n", False), ("version: 1.0.1\nversion: 1.0.2\n", False), ("version: 1.0.1-rc1\n", False)):
            write_text(os.path.join(self.dir, package.PRODUCT + ".cabal"), text)
            if good:
                self.assertEqual(package.declared_version(self.dir), "1.0.1")
            else:
                self.refused("declares no version X.Y.Z", package.declared_version, self.dir)


class Published(Case):
    """The files of a release and the list of their checksums."""

    def bundle(self):
        names = [package.asset_name("v1.0.1", t) for t in TARGETS]
        for name in names:
            write_text(os.path.join(self.dir, name), name)
        write_text(os.path.join(self.dir, "SHA256SUMS"), collect.manifest({n: sha256_bytes(n.encode()) for n in names}))
        return names

    def test_a_bundle_is_the_three_archives_and_their_checksums(self):
        names = self.bundle()
        self.assertEqual(sorted(collect.check_bundle(self.dir, "v1.0.1")), sorted(names))
        write_text(os.path.join(self.dir, names[1]), "changed")
        self.refused(names[1] + " is not what SHA256SUMS says", collect.check_bundle, self.dir, "v1.0.1")
        self.bundle()
        write_text(os.path.join(self.dir, "more"), "")
        self.refused("the bundle holds ", collect.check_bundle, self.dir, "v1.0.1")
        os.remove(os.path.join(self.dir, "more"))
        os.remove(os.path.join(self.dir, names[0]))
        self.refused("the bundle holds ", collect.check_bundle, self.dir, "v1.0.1")


class Controls(Case):
    """A planted fault that is let through, or refused for another reason, ends the check. Otherwise it proves nothing."""

    def run_with(self, check_it, faults, forgotten=()):
        good = os.path.join(self.dir, "good")
        write_text(os.path.join(good, "a"), "good")
        done = [n for n, _change, _reason in faults] + [n for n, _path in forgotten]
        with mock.patch.object(controls, "planted", lambda _target: faults), mock.patch.object(controls, "run_notice_faults"), mock.patch.object(controls, "notice_faults", lambda _target: []), \
                mock.patch.object(controls, "forgotten", lambda _target: list(forgotten)), mock.patch.object(controls, "run_forgotten"), mock.patch.object(controls, "names", lambda _target: done):
            return controls.run_controls(good, self.dir, "linux-x64", check_it, None)

    def test_a_fault_has_to_be_refused_for_its_own_reason(self):
        def check_it(tree):
            with open(os.path.join(tree, "a")) as f:
                held = f.read()
            if held != "good":
                raise Refused("a is " + held)
        fault = lambda reason, text="bad": ("a fault", lambda tree: write_text(os.path.join(tree, "a"), text), reason)
        self.assertEqual(self.run_with(check_it, [fault("a is bad")]), ["a fault"])
        self.refused("control 'a fault' was refused for another reason: a is bad", self.run_with, check_it, [fault("a is worse")])
        self.refused("control 'a fault' was accepted", self.run_with, check_it, [fault("a is bad", "good")])
        self.refused("the controls did not run", self.run_with, check_it, [fault("a is bad"), fault("a is bad")])

    def test_a_control_that_changes_nothing_is_no_control(self):
        with self.assertRaises(Refused), controls.changed(mapping, "SUFFIX_TABLE", mapping.SUFFIX_TABLE):
            pass

    def test_a_forgotten_file_is_missed_by_its_name(self):
        good = os.path.join(self.dir, "good")
        write_text(os.path.join(good, "licenses/x"), "x")
        run = lambda: controls.run_forgotten(good, os.path.join(self.dir, "s"), "linux-x64")
        with mock.patch.object(controls, "forgotten", lambda _target: [("forgotten: x", "x")]):
            for said, words in (("something else", "was refused for another reason: something else"), (None, "was accepted")):
                def asked(tree, _target, said=said):
                    if said and not os.path.exists(os.path.join(tree, "licenses/x")):
                        raise Refused(said)
                with self.subTest(said), mock.patch.object(controls.verify, "check_required", asked):
                    self.refused(words, run)
                subprocess.run(["rm", "-rf", os.path.join(self.dir, "s")], check=True)


if __name__ == "__main__":
    unittest.main()
