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

    OBJECTS = {"simdutf": "libHStext-2.1.3-c55a.a(simdutf.o)", "mime-table": "libHSmime-types-0.1.2.2-LJ5.a(Mime.o)", "c2hs-loader": "libHSunix-2.8.7.0-1f.a(DynamicLinker.o)", "prim-ref": "libHSprimitive-0.9.1.0-x.a(PrimVar.o)",
               "blowfish": "libHScrypton-1.0.6-x.a(Box.o)", "des": "libHScrypton-1.0.6-x.a(TripleDES.o)", "twofish": "libHScrypton-1.0.6-x.a(Twofish.o)"}
    FINE = ("libHStext-2.1.3-c55a.a(Validate.o)", "libHScrypton-1.0.6-x.a(Primitive.o)", "libHScrypton-x509-1.7.7-x.a(Box.o)", "libHSprimitive-0.9.1.0-x.a(MutVar.o)", "libHSunix-2.8.7.0-1f.a(Files.o)")

    def maps(self, *objects):
        """The same objects in the maps of the two linkers, one with and one without Apple's number before the member."""
        paths = [D + "/ghc/lib/" + o for o in objects]
        return ((apple(*paths), True), (apple(*(p.replace(".a(", ".a[12](") for p in paths)), True), (gnu(paths, [p.split("(")[0] for p in paths]), False))

    def test_each_is_seen_in_the_maps_of_both_linkers(self):
        self.assertEqual(set(self.OBJECTS), set(mapping.ABSENT))
        for name, o in self.OBJECTS.items():
            for text, macos in self.maps(self.FINE[0], o):
                with self.subTest(name, macos=macos):
                    self.assertEqual(inventory.absent_objects(text, macos), {name})
                    with self.assertRaises(Refused) as e:
                        inventory.check_absent(text, macos)
                    self.assertIn("linked, and its terms are in no archive: " + name, str(e.exception))

    def test_their_neighbours_are_fine(self):
        for text, macos in self.maps(*self.FINE):
            inventory.check_absent(text, macos)

    def test_a_library_that_was_only_offered_was_not_taken(self):
        text = gnu([D + "/ghc/lib/" + self.FINE[0]], [D + "/ghc/lib/libHSmime-types-0.1.2.2-LJ5.a"])
        self.assertEqual(inventory.absent_objects(text, False), set())

    def test_a_map_without_members_answers_nothing(self):
        for text, macos in ((apple(STUB), True), ("", True), ("", False), (gnu([], ["/x.o"]), False)):
            with self.subTest(text[:20]), self.assertRaises(Refused):
                inventory.check_absent(text, macos)


class Targets(unittest.TestCase):
    def test_an_intel_mac_is_refused_with_a_reason(self):
        with self.assertRaises(Refused) as e:
            require_target("macos-x64")
        self.assertIn("no archive for Macs with an Intel processor from v1.0.1 on", str(e.exception))
        self.assertEqual({"linux-arm64", "linux-x64", "macos-arm64"}, set(pins.GHC) & set(pins.CABAL) & set(pins.MISE) & set(build.TRIPLE))
        self.assertFalse(any("-keep-tmp-files" in lock.project_file(lock.read_lock(), t, "/g", "/m") for t in pins.GHC))


if __name__ == "__main__":
    unittest.main()
