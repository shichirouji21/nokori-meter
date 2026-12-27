"""The check of the notices, on small stand-ins for the upstream sources. The same faults are planted in the real archive on
every platform (controls.py)."""

import ast
import os
import re
import tempfile
import unittest
from unittest import mock

import controls
import inventory
import mapping
import notices
import package
import scan
import sources
import upstream
import verify
from common import Refused, read_text, write_text

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def imported(name):
    """The modules of this directory that a module imports, also inside of functions, by any form of import."""
    found = set()
    for node in ast.walk(ast.parse(read_text(os.path.join(HERE, name + ".py")))):
        if isinstance(node, ast.Import):
            found |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            found.add((node.module or "").split(".")[0])
    return {m for m in found if os.path.exists(os.path.join(HERE, m + ".py"))}


class Independence(unittest.TestCase):
    def test_the_check_reaches_no_code_that_writes_notices(self):
        seen, waiting = set(), ["notices"]
        while waiting:
            name = waiting.pop()
            if name not in seen:
                seen.add(name)
                waiting += imported(name)
        self.assertEqual(seen, {"notices", "native", "scan", "sources", "lock", "mapping", "pins", "common"})
        for name in seen:
            self.assertNotRegex(read_text(os.path.join(HERE, name + ".py")), r"importlib|__import__|exec\(|eval\(|run_path|run_module", name)

    def test_this_test_would_see_an_import_inside_a_function(self):
        self.assertIn("sources", imported("scan"))  # in main() only
        self.assertIn("inventory", imported("verify"))


class World(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.dir = held.name

    def enter(self, **how):
        w = upstream.world(os.path.join(self.dir, "world"), **how)
        self.fetched, self.tree, self.checkout = w.__enter__()
        self.addCleanup(w.__exit__, None, None, None)
        self.good = lambda: verify.Notices(self.tree, "linux-x64", "1.0.1", self.checkout, self.fetched)

    def refused(self, words, call, *args):
        with self.assertRaises(Refused) as e:
            call(*args)
        self.assertIn(words, str(e.exception))
        return str(e.exception)


class Faults(World):
    def test_the_good_archive_passes_and_every_planted_fault_is_refused_for_its_reason(self):
        self.enter()
        scratch = os.path.join(self.dir, "scratch")
        os.mkdir(scratch)
        controls.run_notice_faults(self.tree, scratch, self.good())

    def test_a_check_that_lets_a_fault_pass_is_seen(self):
        self.enter()
        good = self.good()
        for part, control in (("extract_differences", "one part less of the runtime system's extract"), ("program_differences", "no row of publicsuffixlist in the archive")):
            faults = [f for f in controls.notice_faults("linux-x64") if f[0] == control]
            scratch = os.path.join(self.dir, part)
            os.mkdir(scratch)
            with self.subTest(part), mock.patch.object(controls, "notice_faults", lambda _target: faults), mock.patch.object(notices, part, lambda *_a: []):
                # Another part may refuse as well, but then for another reason.
                self.assertRegex(self.refused("control %r was " % control, controls.run_notice_faults, self.tree, scratch, good), "was accepted|was refused for another reason")

    def test_every_difference_is_reported_and_not_only_the_first(self):
        self.enter()
        good = self.good()
        base = os.path.join(self.tree, "licenses")
        os.remove(os.path.join(base, "ghc/bytestring-0.12.2.0/LICENSE"))
        write_text(os.path.join(base, "works/decaf/LICENSE.txt"), "x")
        write_text(os.path.join(base, "works/more/LICENSE"), "x")
        said = self.refused("3 differences", notices.check, good.expected, self.tree)
        for words in ("ghc/bytestring-0.12.2.0/LICENSE is not there", "works/decaf/LICENSE.txt is not the text of its source", "works/more/LICENSE is there, and no component has it"):
            self.assertIn(words, said)

    def test_a_work_without_terms_that_turns_up_in_the_program_is_refused(self):
        self.enter()
        good = self.good()
        with open(os.path.join(self.tree, verify.PROGRAM), "ab") as f:
            f.write(b"\0Network.Mime\0")
        self.refused("the program has mime-table inside", good.check, self.tree)

    def test_the_runtime_system_and_another_library_may_have_the_compilers_text_only_by_their_own_source(self):
        self.enter()
        texts = self.good().expected.texts
        self.assertEqual(texts["ghc/rts-1.0.2/LICENSE"], upstream.COMPILER)
        self.assertNotEqual(texts["ghc/ghc-bignum-1.3/LICENSE"], upstream.COMPILER)
        with mock.patch.object(mapping, "WITHOUT_TEXT", {}):
            self.refused("ghc/rts-1.0.2 has no licence file of its own", self.good)


class Expectations(World):
    """What the check reads from a source, and what it refuses to guess."""

    def expect(self, words, **files):
        with tempfile.TemporaryDirectory() as d, upstream.world(d, **files) as (fetched, tree, _checkout):
            held = package.upstream(sources.Sources, fetched, os.path.join(tree, "licenses/sources"))
            self.refused(words, notices.expect, held, "linux-x64", "1.0.1", b"own")

    def client(self, **change):
        files = dict(upstream.CLIENT)
        files.update({k.replace("_", "."): v for k, v in change.items()})
        return {k: v for k, v in files.items() if v is not None}

    def test_a_licence_that_nobody_read_is_refused(self):
        self.expect("declares the licence AGPL-3, and nobody has read what it asks", client=dict(upstream.CLIENT, **{"http-client.cabal": upstream.cabal("http-client", "0.7.19", "AGPL-3")}))

    def test_a_named_file_that_is_missing_is_refused(self):
        self.expect("has no file TERMS", client=dict(upstream.CLIENT, **{"http-client.cabal": upstream.cabal("http-client", "0.7.19", "MIT", "license-files: LICENSE, TERMS\n")}))

    def test_a_licence_file_that_nothing_names_is_refused(self):
        self.expect("has the file NOTICE, which neither its Cabal file nor mapping.py names", client=dict(upstream.CLIENT, NOTICE=upstream.licence("Somebody")))

    def test_the_source_of_another_version_is_refused(self):
        self.expect("is the source of http-client 0.7.18", client=dict(upstream.CLIENT, **{"http-client.cabal": upstream.cabal("http-client", "0.7.18", "MIT")}))
        self.expect("is the source of bytestring 0.12.1.0", ghc={"libraries/bytestring/bytestring.cabal": upstream.cabal("bytestring", "0.12.1.0")})

    def test_ghc_writes_some_versions_into_its_own_files_when_it_is_built(self):
        for template, version in (("@ProjectVersionMunged@", "9.10.3"), ("@ProjectVersionForLib@.0", "9.1003.0")):
            files = {"x.cabal.in": upstream.cabal("x", template).encode()}
            self.assertEqual(notices.described(files, "x", version, "x"), ("BSD3", ["LICENSE"]))
            self.refused("is the source of x " + version, notices.described, files, "x", "9.10.2", "x")


class Works(World):
    def test_the_licence_of_a_work_is_the_one_that_its_own_cabal_file_declares(self):
        self.enter()
        for licence, words in (("MIT", "publicsuffixlist declares the licence BSD3, and mapping.py says MIT"), ("Beerware", "nobody has read what the licence Beerware of publicsuffixlist asks")):
            with self.subTest(licence), mock.patch.object(mapping, "WORKS", tuple(w._replace(licence=licence) if w.cabal else w for w in mapping.WORKS)):
                self.refused(words, self.good)


class Extracts(World):
    def test_which_files_name_a_holder(self):
        for text in ("/* (c) The GHC Team, 1998-2008 */", "(c) Lennart Augustsson\n", "-- Copyright   : (c) 2009, 2010 Bryan", "Copyright 2012 Ed", "copyright: 2003", "\u00a9 1991-2023 Unicode", "released into the\n * public domain",
                     "Public domain by Andrew M.", "no copyright is claimed", "Creative Commons", "CC0 1.0", "(C) Ross Paterson 2010", "Copyright (c) Koz Ross 2021",
                     # an earlier form of this reading did not see these, and the extracts had files with nothing else
                     "(c) wren romano 2016", "Copyright   :  Bas van Dijk 2013", "(c) University of Durham, Ben Medlock 2001", "-- (c) GHC Developers", "the copyright holders", "\u00a9 someone"):
            with self.subTest(text):
                self.assertTrue(notices.STATEMENT.search(text.encode("utf-8")))
                self.assertTrue(inventory.HOLDER.search(text), "the code that writes does not see it")
        for text in ("f(c) + 1", "memcpy(c)", "the domain is public", "caution"):
            with self.subTest(text):
                self.assertFalse(notices.STATEMENT.search(text.encode("utf-8")))
        # A file in Latin-1, which the code that writes would lose, and a table of numbers with the same byte.
        self.assertTrue(notices.STATEMENT.search(b"# \xa9 1999 Someone"))
        self.assertFalse(notices.STATEMENT.search(b"\x00\x00\xa9\x05\x60\x10"))

    def test_the_lines_of_a_file_that_name_a_holder(self):
        self.assertEqual(notices.statements(b"int a;\r\n  /* (c) A 2001 */\r\nint b;\n// Copyright B\n"), ["/* (c) A 2001 */", "// Copyright B"])
        self.assertEqual(notices.statements(b" * is in the public\n * domain\n"), [])  # it names the file, and no single line
        self.assertIsNone(notices.statements(b"int a;\n"))

    def needed(self, files):
        return {f: said for f, said in ((f, notices.statements(d)) for f, d in files.items()) if said is not None}

    def test_a_holder_outside_of_the_comments_is_written_as_well(self):
        files = {"a.c": b"/* Copyright 2001 A */\nconst char x[] = \"a 1.4 Copyright 2001 A and B\";\nint y; /* (c) 2003 C */\n"}
        text = inventory.notices_in_source("hackage", "x", files)
        self.assertEqual([c for _f, c in notices.parse_extract(text)], ["/* Copyright 2001 A */", "/* (c) 2003 C */", "const char x[] = \"a 1.4 Copyright 2001 A and B\";", "int y; /* (c) 2003 C */"])
        self.assertEqual(notices.extract_differences("p", files, self.needed(files), text), [])

    def test_an_extract_is_read_back_as_it_was_written(self):
        files = {"a.c": b"/* Copyright 2001 A */\nint a;\n", "b/c.hs": b"-- Copyright 2001 B\n-- == Heading\n\nx = 1\n", "d.c": b"/* Copyright 2001 A */\n", "e.sh": b"echo Copyright 2001 E\n", "f.c": b"int f;\n"}
        text = inventory.notices_in_source("hackage", "x", files)
        self.assertEqual(notices.parse_extract(text), [(["a.c", "d.c"], "/* Copyright 2001 A */"), (["b/c.hs"], "-- Copyright 2001 B\n-- == Heading"), (["e.sh"], "echo Copyright 2001 E")])
        self.assertEqual(notices.extract_differences("p", files, self.needed(files), text), [])
        self.refused("begins like the name of a file", inventory.notices_in_source, "hackage", "x", {"a.c": b"/* Copyright 2001 A\n@@ x */"})

    def test_what_is_wrong_with_an_extract(self):
        files = {"a.c": ("/* Copyright 2001 A\n * %s */" % upstream.TERMS).encode(), "b.c": b"/* Copyright 2002 B */"}
        for text, words in (("@@ a.c\n/* Copyright 2001 A\n", "lacks the terms that stand in a.c"), ("@@ a.c\n/* Copyright 2001 X\n", "do not stand in a.c"), ("@@ c.c\nx\n", "do not stand in c.c"), ("@@ a.c\n", "without words"),
                            ("words\n", "without a file"), ("", "does not name 2 files of its source that name a holder: a.c, b.c")):
            with self.subTest(words):
                self.assertTrue(any(words in w for w in notices.extract_differences("p", files, self.needed(files), text)))

    def test_one_of_two_holders_in_a_file_is_missed(self):
        files = {"a.c": b"/* Copyright 2001 A */\nint a;\n/* (c) B 2002 */\n"}
        self.assertEqual(notices.extract_differences("p", files, self.needed(files), "@@ a.c\n/* Copyright 2001 A */\n"), ["p/NOTICES-IN-SOURCE.txt lacks 1 lines that name a holder in a.c: /* (c) B 2002 */"])

    def test_a_file_in_which_only_the_code_that_writes_finds_a_holder_is_refused(self):
        files, text = {"a.c": b"/* made by A */\n", "b.c": b"/* (c) B 2002 */\n"}, "@@ a.c\n/* made by A */\n"
        self.assertEqual(notices.extract_differences("p", files, {}, text), ["p/NOTICES-IN-SOURCE.txt names a.c, in which this check finds no holder: it reads less than the code that writes"])
        # More than what is needed, but with a holder: a file under a rule of EXCLUDED may stand there.
        self.assertEqual(notices.extract_differences("p", files, {}, "@@ b.c\n/* (c) B 2002 */\n"), [])

    def test_a_rule_excludes_what_it_says_and_nothing_beside_it(self):
        excluded = lambda *a: notices.excluded(*a)
        self.assertEqual(excluded("hackage", "x", "x.cabal"), "Cabal files")
        self.assertIsNone(excluded("ghc", "x", "x.cabal"))  # GHC's are not shipped
        self.assertEqual(excluded("ghc", "x", "LICENSE"), "licence files")
        self.assertIsNone(excluded("ghc", "x", "src/LICENSE"))
        self.assertEqual(excluded("hackage", "tzdata", "tzdata/zone.tab"), "time zone tables")
        self.assertIsNone(excluded("hackage", "other", "tzdata/zone.tab"))
        for path in ("src/Data/Tests.hs", "cbits/readme.c", "RtsProbes.d", "docs.hs", "latest/x.c", "src/Test/QuickCheck/Arbitrary.hs", "Network/TLS/Util/ASN1.hs", "src/Prettyprinter/Render/Util/Panic.hs", "src/doc/x.c"):
            self.assertIsNone(excluded("ghc", "x", path), path)
        # At the top of a package the name of a directory counts, but not against what a library compiles.
        for path, rule in (("tests/X.hs", "tests and examples"), ("util/X.hs", "tests and examples"), ("docs/x.c", "documentation")):
            self.assertEqual((excluded("ghc", "x", path), excluded("ghc", "x", path, {path})), (rule, None))
        self.assertEqual(excluded("ghc", "x", "include/Makefile", {"include/Makefile"}), "build system")

    def test_a_holder_in_what_a_library_compiles_is_needed_wherever_it_lies(self):
        client = dict(upstream.CLIENT, **{"util/Network/Small.hs": "-- (c) Somebody Else 2003\nmodule Network.Small where\n", "util/Tool.hs": "-- (c) A Tool 2004\nmodule Tool where\n",
                                          "http-client.cabal": upstream.cabal("http-client", "0.7.19", "MIT", library="  hs-source-dirs: ., publicsuffixlist, util\n  other-modules: Network.Small\n")})
        answers = upstream.ANSWERS.replace("lead\thackage/http-client-0.7.19\tpublicsuffixlist/\t", "lead\thackage/http-client-0.7.19\tutil/**\t3\tterms\ta directory with two files by others\nlead\thackage/http-client-0.7.19\tpublicsuffixlist/\t")
        self.enter(client=client, answers=answers)
        said = self.refused("haskell/http-client-0.7.19/NOTICES-IN-SOURCE.txt does not name 1 files", lambda: self.good().check(self.tree))
        self.assertIn("util/Network/Small.hs", said)
        self.assertNotIn("util/Tool.hs", said)


class Leads(World):
    """The check of an archive searches the sources again and needs an answer for each lead."""

    def test_the_whole_search_belongs_to_the_check(self):
        self.enter()
        self.assertEqual(sum(map(len, self.good().leads.values())), 6)
        held = read_text(scan.DISPOSITIONS)
        for old, new, words in (("lead\tghc/rts-1.0.2\tAdjustor.c\t1\tterms\tby Someone\n", "", "ghc/rts-1.0.2: Adjustor.c (holder) has no answer"),
                                ("input\tghc\t", "input\tghc\t%s\ninput\tother\t" % ("0" * 64), "not read for works of others in this form (dispositions.tsv): ghc"),
                                ("lead\tghc/rts-1.0.2\tAdjustor.c", "lead\tghc/rts-1.0.2\tGone.c\t0\twork:decaf\tby reading\nlead\tghc/rts-1.0.2\tAdjustor.c", "answers for files that are not there: ghc/rts-1.0.2: Gone.c")):
            with self.subTest(words):
                self.assertEqual(held.count(old), 1)
                write_text(scan.DISPOSITIONS, held.replace(old, new))
                self.refused(words, self.good)
        write_text(scan.DISPOSITIONS, held)
        self.good()


class SuffixList(unittest.TestCase):
    def test_the_rule_of_the_generator(self):
        # By hand: a node at the end of a rule becomes empty, so the order of the rules counts.
        self.assertEqual(notices.suffix_trees("a.b\nb\nc.b x\n// d\n\n!E.f\n"), [{"b": {"c": {}}}, {"f": {"e": {}}}])
        self.assertEqual(notices.suffix_trees("\u516c\u53f8.cn\n")[0], {"cn": {"xn--55qx5d": {}}})
        self.assertEqual(notices.serialized({"b": {}, "a": {"c": {}}}), b"a\0c\0\0\0b\0\0\0")


class Table(unittest.TestCase):
    ROWS = [notices.Row("a", "1", "MIT", "haskell/a-1", ""), notices.Row("b", "2", "BSD3", "ghc/b-2", "its text has two conditions")]
    GOOD = notices.HEADER + "\na\t1\tMIT\tx\tlicenses/haskell/a-1\t\nb\t2\tBSD3\tx\tlicenses/ghc/b-2\tits text has two conditions\n"

    def test_the_rows_are_the_components(self):
        self.assertEqual(notices.row_differences(self.ROWS, self.GOOD), [])
        for text, words in ((self.GOOD.replace("a\t1\tMIT", "a\t1\tBSD3"), "says 'BSD3' of a 1 for the licence"), (self.GOOD.replace("ghc/b-2", "ghc/b"), "for the place"), (self.GOOD.replace("two", "three"), "for the remark"),
                            (self.GOOD.replace("b\t2", "b\t3"), "has no b 2"), (self.GOOD + "c\t1\tMIT\tx\tlicenses/c\t\n", "has c 1, which is no component"), (self.GOOD + "a\t1\tMIT\tx\tlicenses/haskell/a-1\t\n", "twice"),
                            ("", "is not a table"), (self.GOOD.replace("\tremark", ""), "is not a table"), (re.sub("(?m)^a.*$", "a\t1", self.GOOD), "is not a table")):
            with self.subTest(words):
                self.assertTrue(any(words in w for w in notices.row_differences(self.ROWS, text)))


class Absent(unittest.TestCase):
    """A work whose terms are in no archive is looked for in the finished program, by a text or a table of its own."""

    def test_each_is_refused_when_the_program_has_it(self):
        with tempfile.TemporaryDirectory() as d, upstream.world(d) as (fetched, tree, checkout):
            expected = notices.expect(package.upstream(sources.Sources, fetched, tree + "/licenses/sources"), "linux-x64", "1.0.1", b"x")
            rows = {r.component for r in expected.rows}
            good = b"program " + expected.suffix_table + b" end"
            self.assertEqual(notices.program_differences(good, expected, rows), [])
            mac = notices.expect(package.upstream(sources.Sources, fetched, tree + "/licenses/sources"), "macos-arm64", "1.0.1", b"x")
            self.assertEqual((set(mapping.ABSENT) - set(expected.absent), set(mapping.ABSENT) - set(mac.absent)), ({"ryu"}, set()))
            for witness in mapping.ABSENT["ryu"].witnesses:  # the row is in the archives for Linux; in a program for macOS nothing would say it
                self.assertEqual(notices.program_differences(good + witness, expected, rows), [])
                self.assertIn("the program has ryu inside", notices.program_differences(good + witness, mac, rows)[0])
            for name, absent in expected.absent.items():
                for witness in absent.witnesses:
                    with self.subTest(name, witness=witness):
                        self.assertGreaterEqual(len(witness), 7)
                        self.assertEqual(notices.program_differences(good + witness, expected, rows), ["the program has %s inside (%s), and no archive has its terms" % (name, absent.what)])

    def test_a_routine_that_the_linker_may_take_and_strip_is_only_looked_for_there(self):
        self.assertEqual({n for n, a in mapping.ABSENT.items() if not a.objects}, {"macfuse-procfs", "ryu"})
        self.assertEqual(len(mapping.ABSENT["acklam-invnorm"].witnesses[1]), 8)  # the first number of the algorithm, as a program has it
        self.assertTrue(all(a.witnesses for a in mapping.ABSENT.values()))


class WithoutText(unittest.TestCase):
    """A work whose origin states no licence, or another one than its distributor. Its row has the words that the owner
    decided on, and points to the text of who distributes it."""

    ROW = "no licence stated by the origin; distributed by crypton under BSD-3-Clause"
    # By hand, from the decisions: the words, whose text it is, and the archives whose program has the routine.
    DECIDED = {"aes-tutorial": (ROW, "haskell/crypton-1.0.6", {"linux-x64", "linux-arm64", "macos-arm64"}, "Laurent Haan"), "intel-gfmul": (ROW, "haskell/crypton-1.0.6", {"linux-x64"}, "323640"),
               "deque-ppopp13": ("no software licence stated by the origin, which says Copyright 2013 ACM; distributed by GHC under BSD-3-Clause", "ghc/rts-1.0.2", {"linux-x64", "linux-arm64", "macos-arm64"}, "Copyright \u00a9 2013 ACM"),
               "mach-clock": ("its origin says: CC BY-SA 3.0; distributed by hourglass under BSD3", "haskell/hourglass-0.2.12", {"macos-arm64"}, "https://stackoverflow.com/a/6725161"),
               "popcount-article": ("its origin says: CC BY-SA 3.0; distributed by text under BSD-2-Clause", "ghc/text-2.1.3", {"linux-x64"}, "https://en.wikipedia.org/wiki/Hamming_weight"),
               "itoa-0.4": ("its origin says: Released under GPLv3; distributed by bytestring under BSD-3-Clause", "ghc/bytestring-0.12.2.0", {"linux-x64", "linux-arm64", "macos-arm64"}, "Released under GPLv3")}

    def test_each_has_the_words_of_its_decision(self):
        self.assertEqual({w.name: (w.licence, w.place) for w in mapping.WORKS if w.place}, {n: d[:2] for n, d in self.DECIDED.items()})
        self.assertFalse([w.name for w in mapping.WORKS if bool(w.texts) == bool(w.place)])

    def test_each_is_in_the_archives_whose_program_has_the_routine(self):
        for target in ("linux-x64", "linux-arm64", "macos-arm64"):
            text, words = re.sub(r"\s+", " ", package.notice("1.0.1", target)), str(verify.required(target))
            rows = {c.name: (c.licence, c.place) for c in inventory.components(target, [], ())}
            faults = [name for name, _how, _reason in controls.notice_faults(target)]
            for name, (licence, place, targets, said) in self.DECIDED.items():
                with self.subTest(target=target, name=name):
                    there = target in targets
                    self.assertEqual(rows.get(name), (licence, place) if there else None)
                    self.assertEqual((said in text, "no row of %s in the archive" % name in faults), (there, there))
                    if name != "aes-tutorial":
                        self.assertEqual(said in words, there)
            for said in ("complied", "in order", "defect", "allowed", "violat", "infring", "permitted"):
                self.assertNotIn(said, package.origins(target))

    def test_the_verifier_reads_the_rows_and_the_target_by_itself(self):
        with tempfile.TemporaryDirectory() as d, upstream.world(d) as (fetched, tree, checkout):
            held = os.path.join(tree, "licenses")
            for target, there in (("linux-x64", True), ("linux-arm64", False)):
                expected = notices.expect(package.upstream(sources.Sources, fetched, held + "/sources"), target, "1.0.1", b"x")
                self.assertEqual([r.component for r in expected.rows if r.component in self.DECIDED], ["aes-tutorial"] + ["intel-gfmul"] * there + ["itoa-0.4", "deque-ppopp13"] + ["popcount-article"] * there)
            for place in ("", "haskell/other-1.0"):
                with mock.patch.object(mapping, "WORKS", tuple(w._replace(place=place) if w.place else w for w in mapping.WORKS)), self.assertRaises(Refused):
                    notices.expect(package.upstream(sources.Sources, fetched, held + "/sources"), "linux-x64", "1.0.1", b"x")

    def test_a_text_with_nothing_in_it_is_not_written(self):
        with tempfile.TemporaryDirectory() as d, upstream.world(d) as (fetched, tree, checkout), self.assertRaises(Refused) as e:
            inventory.licence_files("linux-x64", "1.0.1", package.upstream(inventory.Upstream, fetched, tree + "/licenses/sources"), b"MIT\n", package.notice("1.0.1", "linux-x64"), package.relinking())
        self.assertIn("no text in nokori-meter/LICENSE", str(e.exception))

    def test_the_code_that_writes_needs_the_text_as_well(self):
        with tempfile.TemporaryDirectory() as d, upstream.world(d) as (fetched, tree, checkout):
            made = lambda: inventory.licence_files("linux-x64", "1.0.1", package.upstream(inventory.Upstream, fetched, tree + "/licenses/sources"), b"x" * 60, package.notice("1.0.1", "linux-x64"), package.relinking())
            self.assertIn(b"\naes-tutorial\t", made()["COMPONENTS.tsv"])
            with mock.patch.object(mapping, "WORKS", tuple(w._replace(place="haskell/other-1.0") if w.place else w for w in mapping.WORKS)), self.assertRaises(Refused) as e:
                made()
            self.assertIn("aes-tutorial has no text of its own, and haskell/other-1.0 has none either", str(e.exception))


if __name__ == "__main__":
    unittest.main()
