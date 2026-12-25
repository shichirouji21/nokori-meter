"""What the linker's map says: every linked file has an owner, and works without terms are not among them."""

import unittest

import build
import inventory
import lock
import mapping
import pins
from common import Refused, require_target

D = "/work"
STUB = "/Library/Developer/CommandLineTools/SDKs/MacOSX.sdk/usr/lib/libSystem.tbd"
PLAN = {"install-plan": [{"id": "alpha-1.0-abc", "pkg-name": "alpha", "pkg-version": "1.0"}, {"id": "own", "pkg-name": build.PRODUCT, "pkg-version": "1.0.1", "component-name": "exe:nokori"}]}


def apple(*files):
    """A map as Apple's linker writes it."""
    return "# Path: x\n# Object files:\n[  0] linker synthesized\n%s\n# Sections:\n# Address\tSize\n" % "\n".join("[%3d] %s" % (i + 1, f) for i, f in enumerate(files))


def gnu(members, loads):
    """A map as GNU ld writes it: first the members that were taken and for whom, then the files that were loaded."""
    return "Archive member included to satisfy reference by file (symbol)\n\n%s\n\nLinker script and memory map\n\n%s\n" % ("\n".join("%s\n                              x.o (y)" % m for m in members), "\n".join("LOAD " + f for f in loads))


class Apple(unittest.TestCase):
    # As in a real map: our own objects, the one that GHC compiles for the link, and the four kinds of library.
    PROGRAM = [D + "/dist-program/build/x/nokori-tmp/Main.o", D + "/tmp/ghc123_0/ghc_2.o", D + "/dist-program/build/libHSnokori-meter-1.0.1-inplace.a[4](Main.o)", D + "/cabal/store/ghc-9.10.3-x/alpha-1.0-abc/lib/libHSalpha-1.0-abc.a[5](A.o)",
               D + "/ghc/lib/ghc-9.10.3/lib/aarch64-osx-ghc-9.10.3/rts-1.0.2/libHSrts-1.0.2.a(Apply.o)", D + "/gmp/lib/libgmp.a(mul.o)", STUB]

    def observe(self, *files):
        return inventory.observe(apple(*files), True, D, PLAN)

    def test_every_file_has_an_owner(self):
        found = self.observe(*(f.replace("[4]", "").replace("[5]", "") for f in self.PROGRAM))
        self.assertEqual(found, {("own", build.PRODUCT), ("hackage", "alpha-1.0"), ("ghc", "rts-1.0.2"), ("gmp", "gmp-" + pins.GMP_VERSION), ("system", "libSystem.tbd")})
        inventory.check_observed(found, "macos-arm64", ["alpha-1.0"], ["rts-1.0.2"])

    def test_the_launcher_is_its_own_source_and_the_system(self):
        found = self.observe(D + "/tmp/launcher-1.o", STUB)
        inventory.check_launcher(found, "macos-arm64")
        with self.assertRaises(Refused):
            inventory.check_launcher(self.observe(*(f.split("[")[0] if "[" in f else f for f in self.PROGRAM)), "macos-arm64")

    def test_a_good_object_in_another_place_has_no_owner(self):
        for place in ("/launcher.o", "/misc/launcher.o", "/out/launcher.o", "-other/tmp/launcher.o", "/gmp/lib/libother.a", "/cabal/store/ghc-9.10.3-x/beta-1.0-abc/lib/libHSbeta-1.0-abc.a"):
            with self.subTest(place), self.assertRaises(Refused) as e:
                self.observe(D + place)
            self.assertIn("nothing owns the linked file", str(e.exception))
        with self.assertRaises(Refused):
            self.observe("/tmp/launcher.o")

    def test_what_has_to_be_there_is_missed(self):
        found = self.observe(*(f.split("[")[0] if "[" in f else f for f in self.PROGRAM))
        for kind in ("hackage", "ghc", "gmp", "own", "system"):
            with self.subTest(kind), self.assertRaises(Refused) as e:
                inventory.check_observed({o for o in found if o[0] != kind}, "macos-arm64", ["alpha-1.0"], ["rts-1.0.2"])
            self.assertIn("the map shows nothing of: " + kind, str(e.exception))
        with self.assertRaises(Refused) as e:
            inventory.check_observed(found, "macos-arm64", [], ["rts-1.0.2"])
        self.assertIn("not a dependency of the program in the plan: alpha-1.0", str(e.exception))


class Absent(unittest.TestCase):
    """Works whose terms are in no archive. A map that names one of their objects ends the packaging, in both forms."""

    # Where the libraries are, as in the maps of real builds. For macOS cabal takes the vowels out of a package's name, so
    # the name of a file says nothing there; cabal's plan does.
    GHCS = D + "/ghc/lib/ghc-9.10.3/lib/x-ghc-9.10.3/%s/libHS%s.a"
    STORE = D + "/cabal/store/ghc-9.10.3-fe9c/%s/lib/libHS%s.a"
    UNITS = {"QuickCheck": ("2.15.0.1", "QckChck-2.15.0.1-3c0f1a2b", "QuickCheck-2.15.0.1-" + "0e" * 32), "crypton": ("1.0.6", "cryptn-1.0.6-006e2e60", "crypton-1.0.6-" + "0a" * 32), "crypton-x509": ("1.7.7", "cryptn-x509-1.7.7-e9c15e07", "crypton-x509-1.7.7-" + "0b" * 32),
             "primitive": ("0.9.1.0", "prmtv-0.9.1.0-48f6446c", "primitive-0.9.1.0-" + "0c" * 32), "mime-types": ("0.1.2.2", "mm-typs-0.1.2.2-1d2c3b4a", "mime-types-0.1.2.2-" + "0d" * 32)}
    LIBRARIES = {"containers": "containers-0.7-ab12", "bytestring": "bytestring-0.12.2.0-cd34", "text": "text-2.1.3-c55a", "unix": "unix-2.8.7.0-f012"}
    OBJECTS = {"king-graph": ("containers", "Graph.o"), "tiger": ("crypton", "crypton_tiger.o"), "ryu-modules": ("bytestring", "D2S.o"), "rc4": ("crypton", "crypton_rc4.o"), "acklam-invnorm": ("QuickCheck", "Test.o"), "simdutf": ("text", "simdutf.o"), "mime-table": ("mime-types", "Mime.o"), "c2hs-loader": ("unix", "DynamicLinker.o"), "prim-ref": ("primitive", "PrimVar.o"), "blowfish": ("crypton", "Box.o"), "des": ("crypton", "TripleDES.o"), "twofish": ("crypton", "Twofish.o"), "whirlpool": ("crypton", "crypton_whirlpool.o"),
               "bcrypt-pbkdf": ("crypton", "BCryptPBKDF.o")}
    FINE = (("text", "Validate.o"), ("crypton", "Primitive.o"), ("crypton-x509", "Box.o"), ("primitive", "MutVar.o"), ("QuickCheck", "Arbitrary.o"), ("unix", "Files.o"))

    SYMBOL = "  (ghczmprim_GHCziTypes_True_closure)\n"  # each real map names symbols of modules, in a form of its linker

    def path(self, name, macos):
        unit = self.LIBRARIES.get(name) or self.UNITS[name][1 if macos else 2]
        return (self.GHCS if name in self.LIBRARIES else self.STORE) % (unit, unit)

    def plan(self, macos):
        return {"install-plan": [{"id": u[1 if macos else 2], "pkg-name": n, "pkg-version": u[0]} for n, u in self.UNITS.items()]}

    def maps(self, *objects):
        """The same objects in the maps of the two linkers, one with and one without Apple's number before the member."""
        mac, linux = ([(self.path(n, macos), o) for n, o in objects] for macos in (True, False))
        return tuple((text + self.SYMBOL, macos) for text, macos in self.members(mac, linux))

    def members(self, mac, linux):
        return ((apple(*("%s(%s)" % x for x in mac)), True), (apple(*("%s[12](%s)" % x for x in mac)), True), (gnu(["%s(%s)" % x for x in linux], [f for f, _o in linux]), False))

    def found(self, text, macos):
        return inventory.absent_objects(text, macos, D, self.plan(macos))

    def test_each_is_seen_in_the_maps_of_both_linkers(self):
        self.assertEqual(set(self.OBJECTS), {n for n, a in mapping.ABSENT.items() if a.objects})
        for name, o in self.OBJECTS.items():
            for text, macos in self.maps(self.FINE[0], o):
                with self.subTest(name, macos=macos):
                    self.assertEqual(self.found(text, macos), {name})
                    with self.assertRaises(Refused) as e:
                        inventory.check_absent(text, macos, D, self.plan(macos))
                    self.assertIn("linked, and its terms are in no archive: " + name, str(e.exception))

    def test_a_module_is_seen_by_its_symbol_where_the_name_of_its_object_says_nothing(self):
        for text, macos in self.maps(("bytestring", "Internal.o")):
            with self.subTest(macos=macos):
                other, ours = ("bytestringzm0zi12zi2zi0zm1f_DataziByteStringzi%s_%s_info" % m for m in (("LazzyziInternal", "chunk"), ("BuilderziRealFloatziInternal", "wrappedAsciiDigit")))
                self.assertEqual(self.found(text + other, macos), set())
                self.assertEqual(self.found(text + ours, macos), {"ryu-modules"})
                with self.assertRaises(Refused) as e:
                    self.found(text.replace(self.SYMBOL, ""), macos)
                self.assertIn("the map names no symbol of a Haskell module", str(e.exception))

    def test_the_objects_are_listed_with_their_component(self):
        for text, macos in self.maps(("text", "Validate.o"), ("crypton", "Box.o"), ("crypton-x509", "Box.o")):
            table = lambda more: inventory.objects_table(text + more, macos, D, self.plan(macos))
            wanted = "crypton\tBox.o\t%s\ncrypton-x509\tBox.o\t%s\ntext\tValidate.o\t%s\n"
            # Something of the first and the third object stayed, and nothing of the second.
            if macos:
                self.assertEqual(table("# Symbols:\n# Address\tSize    \tFile  Name\n0x100000000\t0x00000010\t[  1] _f\n0x100000010\t0x00000010\t[  3] _g\n# Dead Stripped Symbols:\n<<dead>>\t0x00000010\t[  2] _h\n"), wanted % ("stripped", "", ""))
            else:
                first, second, third = ("%s(%s)" % (self.path(n, False), o) for n, o in (("text", "Validate.o"), ("crypton", "Box.o"), ("crypton-x509", "Box.o")))
                # As GNU ld writes it: a long name has the rest on the next line; a section without a place or a size did not stay.
                placed = " .text          0x0000000000401b60      0x5c5 %s\n .rodata.str1.1\n                0x0000000000501000       0x1c %s\n" % (first, third)
                gone = " .text          0x0000000000000000      0x120 %s\n .data          0x0000000000601000        0x0 %s\n .comment       0x0000000000000010       0x2b %s\n" % ((second,) * 3)
                self.assertEqual(table(placed + gone), wanted % ("stripped", "", ""))
                self.assertEqual(table(gone), wanted % (("unknown",) * 3))
                self.assertEqual(table(""), wanted % (("unknown",) * 3))

    def test_a_map_for_macos_without_its_symbols_gives_no_list(self):
        text, macos = self.maps(("text", "Validate.o"))[0]
        with self.assertRaises(Refused):
            inventory.objects_table(text, macos, D, self.plan(macos))

    def test_their_neighbours_are_fine(self):
        for text, macos in self.maps(*self.FINE):
            inventory.check_absent(text, macos, D, self.plan(macos))

    def test_each_is_looked_for_in_something_that_the_program_is_built_from(self):
        parts = {p.name for p in lock.read_lock() if p.use == "program"} | {n.rsplit("-", 1)[0] for n in pins.GHC_LIBRARIES}
        self.assertEqual({a.component for a in mapping.ABSENT.values()} - parts, set())

    def test_a_library_that_was_only_offered_was_not_taken(self):
        text = gnu(["%s(Validate.o)" % self.path("text", False)], [self.path("mime-types", False)]) + self.SYMBOL
        self.assertEqual(self.found(text, False), set())

    def test_a_map_without_members_answers_nothing(self):
        for text, macos in ((apple(STUB), True), ("", True), ("", False), (gnu([], ["/x.o"]), False)):
            with self.subTest(text[:20]), self.assertRaises(Refused):
                inventory.check_absent(text, macos, D, self.plan(macos))


class Targets(unittest.TestCase):
    def test_an_intel_mac_is_refused_with_a_reason(self):
        with self.assertRaises(Refused) as e:
            require_target("macos-x64")
        self.assertIn("no archive for Macs with an Intel processor from v1.0.1 on", str(e.exception))
        self.assertEqual({"linux-arm64", "linux-x64", "macos-arm64"}, set(pins.GHC) & set(pins.CABAL) & set(pins.MISE) & set(build.TRIPLE))
        self.assertFalse(any("-keep-tmp-files" in lock.project_file(lock.read_lock(), t, "/g", "/m") for t in pins.GHC))


if __name__ == "__main__":
    unittest.main()
