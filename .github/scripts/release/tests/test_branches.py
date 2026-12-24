"""The search for branches that Apple's linker may link wrongly, and that only the build for Intel Macs is changed by it."""

import base64
import contextlib
import io
import json
import os
import re
import struct
import tempfile
import unittest
from unittest import mock

import branches
import build
import inventory
import lock
import pins
from common import Refused, read_text, write_text

# Two object files as clang 21.0.0 makes them for x86-64. In both, the function entry2 begins with `jrcxz`.
# BAD: it leads behind the beginning of the next function, entry1: a relocation of one byte.
BAD = base64.b64decode(
    "z/rt/gcAAAEDAAAAAQAAAAQAAAAYAQAAAAAAAAAAAAAZAAAAmAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABgAAAAAAAAAOAEAAAAAAAAYAAAAAAAAAAcAAAAHAAAAAQAAAAAAAABfX3RleHQAAAAAAAAAAAAAX19URVhUAAAAAAAAAAAA"
    "AAAAAAAAAAAAGAAAAAAAAAA4AQAAAAAAAFABAAABAAAAAAQAgAAAAAAAAAAAAAAAADIAAAAYAAAAAQAAAAAAGgAAAAAAAAAAAAIAAAAYAAAAWAEAAAIAAAB4AQAAGAAAAAsAAABQAAAAAAAAAAAAAAAAAAAAAgAAAAIAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAMcAxyeMGuAMAAADDuAEAAADDuAIAAADDBQAAAAAAACkJAAAADwEAAAwAAAAAAAAAAQAAAA8BAAAAAAAAAAAAAABfZW50cnkyAF9lbnRyeTEAAAAAAAAAAA==")
# GOOD: it stays in its own function, and entry1 has an ordinary jump to entry2: a relocation of four bytes.
GOOD = base64.b64decode(
    "z/rt/gcAAAEDAAAAAQAAAAQAAAAYAQAAAAAAAAAAAAAZAAAAmAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABUAAAAAAAAAOAEAAAAAAAAVAAAAAAAAAAcAAAAHAAAAAQAAAAAAAABfX3RleHQAAAAAAAAAAAAAX19URVhUAAAAAAAAAAAA"
    "AAAAAAAAAAAAFQAAAAAAAAA4AQAAAAAAAFABAAABAAAAAAQAgAAAAAAAAAAAAAAAADIAAAAYAAAAAQAAAAAAGgAAAAAAAAAAAAIAAAAYAAAAWAEAAAIAAAB4AQAAGAAAAAsAAABQAAAAAAAAAAAAAAAAAAAAAgAAAAIAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAMcnjBrgDAAAAw7gCAAAAw+kAAAAAAAAAEQAAAAEAAC0JAAAADwEAABAAAAAAAAAAAQAAAA8BAAAAAAAAAAAAAABfZW50cnkyAF9lbnRyeTEAAAAAAAAAAA==")


def bsd(*files):
    text = b"!<arch>\n"
    for name, data in files:
        long = name.encode() + b"\0" * (-len(name) % 8)
        text += b"%-16s%-12d%-6d%-6d%-8s%-10d`\n" % (b"#1/%d" % len(long), 0, 0, 0, b"100644", len(long) + len(data)) + long + data + b"\n" * (len(data) % 2)
    return text


def gnu(*files):
    table = b"".join(n.encode() + b"/\n" for n, _d in files)
    text = b"!<arch>\n" + b"%-48s%-10d`\n" % (b"//", len(table)) + table + b"\n" * (len(table) % 2)
    at = 0
    for name, data in files:
        text += b"%-16s%-12d%-6d%-6d%-8s%-10d`\n" % (b"/%d" % at, 0, 0, 0, b"100644", len(data)) + data + b"\n" * (len(data) % 2)
        at += len(name) + 2
    return text


class Branches(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.dir = held.name

    def put(self, name, data):
        path = os.path.join(self.dir, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def map(self, *entries):
        stub = "/Library/Developer/CommandLineTools/SDKs/MacOSX.sdk/usr/lib/libSystem.tbd"
        lines = ["[%3d] %s" % (i, e) for i, e in enumerate(("linker synthesized", stub) + entries)]
        return "# Path: nokori\n# Arch: x86_64\n# Object files:\n%s\n# Sections:\n" % "\n".join(lines)

    def refused(self, says, *entries):
        with self.assertRaises(Refused) as e:
            branches.check(self.map(*entries))
        self.assertIn(says, str(e.exception))
        return str(e.exception)

    def test_the_two_objects(self):
        self.assertEqual((branches.short_branches(BAD), branches.short_branches(GOOD)), (["__text+0x5"], []))

    def test_an_object_and_archives_without_a_finding(self):
        entries = [self.put("Main.o", GOOD)] + ["%s(odd.o)" % self.put("lib%s.a" % n, form(("a long name of an object.o", GOOD), ("odd.o", GOOD + b"x"))) for n, form in (("bsd", bsd), ("gnu", gnu))]
        self.assertEqual(branches.check(self.map(*entries)), (5, 3))

    def test_a_finding_wherever_it_is(self):
        self.assertIn("Main.o at __text+0x5", self.refused("1 branches of one byte", self.put("Main.o", BAD)))
        for name, form in (("bsd", bsd), ("gnu", gnu)):
            # Also in a member that the map does not name: it could be taken as well.
            archive = self.put("lib%s.a" % name, form(("good.o", GOOD), ("add_n.o", BAD)))
            for member in ("good.o", "add_n.o"):
                with self.subTest(name, member=member):
                    self.assertIn("lib%s.a(add_n.o) at __text+0x5" % name, self.refused("branches of one byte", self.put("Main.o", GOOD), "%s(%s)" % (archive, member)))

    def test_what_cannot_be_looked_at_is_no_good_result(self):
        whole = bsd(("good.o", GOOD), ("more.o", GOOD))
        others = {"not there": None, "empty": b"", "text": b"not an object", "cut": GOOD[:60], "an archive with nothing": b"!<arch>\n", "a cut archive": whole[:-20], "a cut header": whole + b"x" * 30, "a broken header": whole.replace(b"`\n", b"??", 1),
                  "an archive with something else": bsd(("good.o", GOOD), ("x.o", b"BC\xc0\xde" + b"\0" * 60)), "for another CPU": struct.pack("<2I", 0xFEEDFACF, 0x0100000C) + GOOD[8:], "a program": GOOD[:12] + struct.pack("<I", 2) + GOOD[16:],
                  "relocations beyond the end": GOOD.replace(struct.pack("<2I", *struct.unpack_from("<2I", GOOD, 32 + 72 + 56)), struct.pack("<2I", 10 ** 6, 1), 1)}
        for name, data in others.items():
            with self.subTest(name):
                path = os.path.join(self.dir, "missing.o") if data is None else self.put("x", data)
                self.refused("cannot be looked at", self.put("Main.o", GOOD), path)
        for text in ("", "# Object files:\n# Sections:\n", self.map(), "Linker script and memory map\nLOAD /x.a\n"):
            with self.subTest(text=text[:30]), self.assertRaises(Refused):
                branches.check(text)


class Builds(unittest.TestCase):
    """What the four builds call. A stand-in takes the place of every command."""

    def build(self, target, directory, step, link_map=None):
        b, called = build.Build(target, directory, directory), []
        b.source = b.work

        def run(argv, **_how):
            called.append([str(a).replace(directory, "W") for a in argv])
            for a in called[-1]:
                if link_map and "launcher.map" in a:
                    write_text(os.path.join(directory, "launcher.map"), link_map)
            return ""
        with mock.patch.object(build, "run", run), mock.patch.object(b, "unpack", lambda _archive, name: os.path.join(directory, name)), mock.patch.object(b, "finish", lambda *_a: None), contextlib.redirect_stdout(io.StringIO()):
            step(b)
        return called

    def test_only_the_gmp_for_intel_macs_is_built_without_assembly(self):
        for target in pins.GHC:
            for name in ("gmp", "gmp-again"):
                with self.subTest(target, name=name), tempfile.TemporaryDirectory() as d:
                    called = self.build(target, d, lambda b: b.big_numbers("archive", name))
                    self.assertEqual(["--disable-assembly" in called[0], [c[0] for c in called], called[2][-1]], [target == "macos-x64", ["./configure", "make", "make", "make"], "check"])

    def test_the_program_for_intel_macs_is_looked_at_when_it_is_linked_and_when_it_is_linked_again(self):
        for target, name, data, good in (("macos-x64", "program", GOOD, True), ("macos-x64", "program", BAD, False), ("macos-x64", "again", GOOD, True), ("macos-x64", "again", BAD, False), ("macos-arm64", "program", BAD, True)):
            with self.subTest(target, name=name, good=good), tempfile.TemporaryDirectory() as d:
                b, objects, program = build.Build(target, d, d), os.path.join(d, "libgmp.a"), os.path.join(d, "built")
                plan = {"install-plan": [{"component-name": "exe:nokori", "pkg-name": build.PRODUCT, "bin-file": program}]}
                write_text(program, "x")
                write_text(os.path.join(d, "source/x"), "x")
                os.mkdir(os.path.join(d, "out"))
                with open(objects, "wb") as f:
                    f.write(bsd(("add_n.o", data)))

                def run(argv, **_how):
                    write_text(os.path.join(d, "dist-" + name, "cache/plan.json"), json.dumps(plan))
                    if argv[-1] == "exe:nokori":
                        write_text(os.path.join(d, "maps-" + name, "link.map"), "# Object files:\n[  0] linker synthesized\n[  1] %s(add_n.o)\n# Sections:\n" % objects)
                    return ""
                with mock.patch.object(build, "run", run), mock.patch.object(b, "finish", lambda *_a: None), mock.patch.multiple(build.lock, check_plan=lambda *_a: None, check_program=lambda *_a: None), \
                        contextlib.redirect_stdout(io.StringIO()) as said:
                    if good:
                        b.program(name, os.path.join(d, "out"), tests=False)
                    else:
                        with self.assertRaises(Refused):
                            b.program(name, os.path.join(d, "out"), tests=False)
                self.assertEqual("in the 1 objects of 1 files" in said.getvalue(), good and target == "macos-x64")
                self.assertEqual(os.path.exists(os.path.join(d, "out/nokori")), good)

    def test_the_launcher_for_intel_macs_is_looked_at(self):
        with tempfile.TemporaryDirectory() as d:
            for data, good in ((GOOD, True), (BAD, False), (None, False)):
                path = os.path.join(d, "launcher.o")
                if data:
                    with open(path, "wb") as f:
                        f.write(data)
                elif os.path.exists(path):
                    os.remove(path)
                text = "# Object files:\n[  0] linker synthesized\n[  1] %s\n# Sections:\n" % path
                if good:
                    called = self.build("macos-x64", d, lambda b: b.launcher(d), text)
                    self.assertEqual(called[0][-4:-1] + called[1][:4], ["-c", "-o", "W/tmp/launcher.o", "/usr/bin/clang", "-o", "W/launcher", "W/tmp/launcher.o"])
                    self.assertIn("no branch of one byte in the 1 objects of 1 files", read_text(os.path.join(d, "build.log")))
                else:
                    with self.assertRaises(Refused):
                        self.build("macos-x64", d, lambda b: b.launcher(d), text)

    def linked(self, step):
        """Runs a step of the build for Intel Macs. The stand-in for a compiler puts an object where the command says,
        and the one for a linker writes a map of what it was given: nothing in it is chosen by the test."""
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        d = os.path.realpath(held.name)
        b = build.Build("macos-x64", d, d)
        for name in ("tmp", "out", "source"):
            os.mkdir(os.path.join(d, name))
        stub = "/Library/Developer/CommandLineTools/SDKs/MacOSX.sdk/usr/lib/libSystem.tbd"
        plan = {"install-plan": [{"id": "alpha-1.0-abc", "pkg-name": "alpha", "pkg-version": "1.0"}, {"id": "own", "pkg-name": build.PRODUCT, "pkg-version": "1.0.0", "component-name": "exe:nokori", "bin-file": os.path.join(d, "built")}]}

        def put(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(bsd(("x.o", GOOD)) if path.endswith(".a") else GOOD)

        def linker(path, files):
            write_text(path, "# Path: x\n# Object files:\n[  0] linker synthesized\n%s\n# Sections:\n" % "\n".join("[%3d] %s" % (i + 1, f + ("(x.o)" if f.endswith(".a") else "")) for i, f in enumerate(files + [stub])))

        def run(argv, **_how):
            if "-c" in argv and argv[0].endswith("clang"):
                put(argv[argv.index("-o") + 1])
            elif any(a.startswith("-Wl,-map,") for a in argv):
                linker(next(a for a in argv if a.startswith("-Wl,-map,"))[9:], [a for a in argv if a.endswith(".o")])
            elif argv[0] == "cabal":
                dist = next(a for a in argv if a.startswith("--builddir="))[11:]
                write_text(os.path.join(dist, "cache/plan.json"), json.dumps(plan))
                if argv[-1] == "exe:nokori":
                    # As in a real map: our own objects, the one that GHC compiles for the link, and the four kinds of library.
                    given = [dist + "/build/x86_64-osx/x/nokori-tmp/Main.o", d + "/tmp/ghc123_0/ghc_2.o", dist + "/build/x86_64-osx/libHSnokori-meter-1.0.0-inplace.a", d + "/cabal/store/ghc-9.10.3-x/alpha-1.0-abc/lib/libHSalpha-1.0-abc.a",
                             d + "/ghc/lib/ghc-9.10.3/lib/x86_64-osx-ghc-9.10.3/rts-1.0.2/libHSrts-1.0.2.a", d + "/gmp/lib/libgmp.a"]
                    for f in given:
                        put(f)
                    linker(re.search(r"-optl-Wl,-map,(\S+)", read_text(os.path.join(d, "source/nokori-meter-portable.project"))).group(1), given)
                    write_text(os.path.join(d, "built"), "x")
            return ""
        with mock.patch.object(build, "run", run), mock.patch.object(b, "finish", lambda *_a: None), mock.patch.multiple(build.lock, check_plan=lambda *_a: None, check_program=lambda *_a: None), contextlib.redirect_stdout(io.StringIO()):
            step(b, os.path.join(d, "out"))
        return d, plan

    def test_what_was_looked_at_for_branches_has_an_owner_as_well(self):
        # package.py gives the same maps to the inventory, which knows places and refuses all others.
        d, plan = self.linked(lambda b, out: b.launcher(out))
        text = read_text(os.path.join(d, "out/launcher.map"))
        self.assertEqual(branches.check(text), (1, 1))
        inventory.check_launcher(inventory.observe(text, True, d, plan), "macos-x64")
        for name in ("program", "again"):
            with self.subTest(name):
                d, plan = self.linked(lambda b, out: b.program(name, out, tests=False))
                text = read_text(os.path.join(d, "out/nokori.map"))
                self.assertEqual(branches.check(text), (6, 6))
                observed = inventory.observe(text, True, d, plan)
                self.assertEqual(observed, {("own", build.PRODUCT), ("hackage", "alpha-1.0"), ("ghc", "rts-1.0.2"), ("gmp", "gmp-" + pins.GMP_VERSION), ("system", "libSystem.tbd")})
                inventory.check_observed(observed, "macos-x64", ["alpha-1.0"], ["rts-1.0.2"])

    def test_a_good_object_in_another_place_has_no_owner(self):
        d, plan = self.linked(lambda b, out: b.launcher(out))
        for place in (d + "/launcher.o", d + "/misc/launcher.o", d + "/out/launcher.o", d + "-other/tmp/launcher.o", "/tmp/launcher.o", d + "/gmp/lib/libother.a", d + "/cabal/store/ghc-9.10.3-x/beta-1.0-abc/lib/libHSbeta-1.0-abc.a"):
            with self.subTest(place.replace(d, "WORK")), self.assertRaises(Refused) as e:
                inventory.observe("# Object files:\n[  0] linker synthesized\n[  1] %s\n# Sections:\n" % place, True, d, plan)
            self.assertIn("nothing owns the linked file", str(e.exception))

    def test_the_other_launchers_are_built_as_before(self):
        for target, compiler in (("macos-arm64", "/usr/bin/clang"), ("linux-arm64", "gcc"), ("linux-x64", "gcc")):
            with self.subTest(target), tempfile.TemporaryDirectory() as d:
                called = self.build(target, d, lambda b: b.launcher(d))
                self.assertEqual((len(called), called[0][0], "-c" in called[0]), (1, compiler, False))

    def test_only_the_program_for_intel_macs_keeps_its_temporary_objects(self):
        for target in pins.GHC:
            self.assertEqual("-keep-tmp-files" in lock.project_file(lock.read_lock(), target, "/g", "/m"), target == "macos-x64")


if __name__ == "__main__":
    unittest.main()
