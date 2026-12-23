import copy
import os
import tempfile
import unittest

import collect
import identities
import test_collect
import verify
from common import Refused


class Identities(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        test_collect.make_input(os.path.join(d.name, "in"))
        self.bundle = os.path.join(d.name, "bundle")
        self.held = collect.collect(os.path.join(d.name, "in"), self.bundle, d.name, test_collect.EXPECTED, test_collect.examine)

    def other(self):
        """Another run of the same commit, whose program for one target came out in another form."""
        c = copy.deepcopy(self.held)
        c["run"]["run"] = 8
        c["programs"]["linux-x64"][verify.PROGRAM] = "f" * 64
        return c

    def test_the_tested_programs_are_approved(self):
        lines = identities.check(identities.approve([self.held]), self.bundle, "v1.0.0")
        self.assertEqual([l.split()[0] for l in lines], ["approved"] * 12)

    def test_an_unknown_program_stops_it_and_is_named(self):
        with self.assertRaises(Refused) as e:
            identities.check(identities.approve([self.other()]), self.bundle, "v1.0.0")
        self.assertEqual([l.split()[1:3] for l in str(e.exception).splitlines() if l.startswith("UNKNOWN")], [["linux-x64", verify.PROGRAM]])

    def test_every_tested_form_is_approved(self):
        approved = identities.approve([self.other(), self.held])
        self.assertEqual(len(approved["programs"]["linux-x64"][verify.PROGRAM]), 2)
        self.assertEqual(len(approved["programs"]["linux-arm64"][verify.PROGRAM]), 1)
        identities.check(approved, self.bundle, "v1.0.0")

    def test_refusals(self):
        for name, change in {"another commit": lambda c: c.update(source_sha="c" * 40), "another version": lambda c: c.update(tag="v1.0.1"), "a target less": lambda c: c["programs"].pop("linux-x64"),
                             "no checksum": lambda c: c["programs"]["linux-x64"].update({verify.PROGRAM: None})}.items():
            c = self.other()
            change(c)
            with self.subTest(name), self.assertRaises(Refused):
                identities.approve([self.held, c])
        with self.assertRaises(Refused):
            identities.approve([])
        approved = identities.approve([self.held])
        with self.assertRaises(Refused):
            identities.check(approved, self.bundle, "v1.0.1")
        with self.assertRaises(Refused):
            identities.check(dict(approved, source_sha="c" * 40), self.bundle, "v1.0.0")


if __name__ == "__main__":
    unittest.main()
