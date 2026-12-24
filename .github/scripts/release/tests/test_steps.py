"""That each check is a part of its step. A check that nothing calls passes all of its own tests."""

import contextlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

import archive
import build
import check
import collect
import inventory
import lock
import package
import pins
import scan
import sources
import upstream
import verify
from common import TARGETS, Refused, read_text, write_text
from test_notices import imported


class Reached(Exception):
    """The step went on to what comes after the check."""


def reached(*_a, **_k):
    raise Reached


def refuse(*_a, **_k):
    raise Refused("the check refused")


class Case(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.dir = os.path.realpath(held.name)

    def refused(self, words, call, *args):
        with self.assertRaises(Refused) as e, contextlib.redirect_stdout(io.StringIO()):
            call(*args)
        self.assertIn(words, str(e.exception))


class Builds(Case):
    """What the builds call. A stand-in takes the place of every command."""

    def build(self, target, step, after=lambda argv: ""):
        b, called = build.Build(target, self.dir, self.dir), []

        def run(argv, **_how):
            called.append([str(a).replace(self.dir, "W") for a in argv])
            return after(called[-1])
        with mock.patch.object(build, "run", run), mock.patch.object(b, "unpack", lambda _archive, name: os.path.join(self.dir, name)), mock.patch.object(b, "finish", lambda *_a: called.append(["finish"])):
            step(b)
        return called

    def test_gmp_is_configured_built_checked_and_installed_in_this_order(self):
        for target, compiler, triple in (("macos-arm64", "/usr/bin/clang", "aarch64-apple-darwin"), ("linux-arm64", "gcc", "aarch64-unknown-linux-musl"), ("linux-x64", "gcc", "x86_64-unknown-linux-musl")):
            self.assertEqual(build.TRIPLE[target], triple)
            for name in ("gmp", "gmp-again"):
                with self.subTest(target, name=name):
                    configure, make, tests, install = self.build(target, lambda b: b.big_numbers("archive", name))
                    self.assertEqual(configure, ["./configure", "--prefix=W/gmp", "--build=" + triple, "--host=" + triple, "--disable-shared", "--enable-static", "--with-pic", "CC=%s -std=gnu17" % compiler])
                    self.assertEqual((make[0], make[1][:2], len(make)), ("make", "-j", 2))
                    self.assertEqual((tests[:2], tests[2:]), (make, ["check"]))
                    self.assertEqual(install, ["make", "install"])

    def test_the_launcher_is_one_file_for_the_system_and_leaves_its_map(self):
        for target, compiler, static, link_map in (("macos-arm64", "/usr/bin/clang", False, "-Wl,-map,W/out/launcher.map"), ("linux-arm64", "gcc", True, "-Wl,-Map=W/out/launcher.map"), ("linux-x64", "gcc", True, "-Wl,-Map=W/out/launcher.map")):
            with self.subTest(target):
                compiled, finished = self.build(target, lambda b: b.launcher(os.path.join(self.dir, "out")))
                self.assertEqual((compiled[0], "-static" in compiled, compiled[-1], finished), (compiler, static, link_map, ["finish"]))
                self.assertEqual([a for a in compiled if a.endswith(".c")], [os.path.join(build.HERE, "launcher.c")])
                for flag in ("-Wall", "-Wextra", "-Werror"):
                    self.assertIn(flag, compiled)

    def test_the_program_that_was_built_has_the_packages_of_the_lock_and_the_libraries_of_the_pins(self):
        packages = [lock.Package("alpha", "1", "0" * 64, 0, "0" * 64, "program")]
        for target in TARGETS:
            for number, (libraries, words) in enumerate(((("base-4",), None), (("base-4", "text-2"), "GHC's libraries in the program are not those of pins.py: text-2"))):
                with self.subTest(target, libraries=libraries):
                    self.dir = os.path.join(self.dir, "%s-%d" % (target, number))
                    program, out = os.path.join(self.dir, "built"), os.path.join(self.dir, "out")
                    unit = lambda name, version, *depends, **more: dict({"id": name, "pkg-name": name, "pkg-version": version, "depends": list(depends), "type": "configured"}, **more)
                    plan = {"install-plan": [unit("alpha", "1", "base"), unit("base", "4", type="pre-existing"),
                                             dict(unit(build.PRODUCT, "1", "alpha", "base"), **{"component-name": "exe:nokori", "bin-file": program})]}
                    for path in (program, os.path.join(self.dir, "source/x"), os.path.join(out, "x"), os.path.join(self.dir, "cabal/x")):
                        write_text(path, "x")

                    def after(argv):
                        write_text(os.path.join(self.dir, "dist-program/cache/plan.json"), json.dumps(plan))
                        if argv[-1] == "exe:nokori":
                            write_text(os.path.join(self.dir, "maps-program", "link.map" if target == "macos-arm64" else "nokori.map"), "a map")
                        return ""
                    step = lambda: self.build(target, lambda b: b.program("program", out, tests=False), after)
                    with mock.patch.object(lock, "read_lock", lambda *_a: packages), mock.patch.object(lock, "check_plan", lambda *_a: None), mock.patch.object(lock, "project_file", lambda *_a: ""), mock.patch.object(pins, "GHC_LIBRARIES", libraries):
                        if words:
                            self.refused(words, step)
                        else:
                            self.assertEqual(step()[-1], ["finish"])
                    self.assertEqual(os.path.exists(os.path.join(out, "nokori")), not words)
                    self.dir = os.path.dirname(self.dir)

    def test_the_compile_step_reaches_neither_the_notices_nor_the_search(self):
        seen, waiting = set(), ["build"]
        while waiting:
            name = waiting.pop()
            if name not in seen:
                seen.add(name)
                waiting += imported(name)
        self.assertEqual(seen, {"build", "lock", "pins", "common"})


class Packaging(Case):
    def main(self, **stubs):
        """package.main() with a stand-in for every step that `stubs` does not name."""
        argv = ["package.py", "--state", "candidate", "--tag", "v1.0.1"] + [x for n in ("source", "source-sha", "tooling-sha", "downloads", "build", "dist") for x in ("--" + n, os.path.join(self.dir, n))]
        quiet = {(package, "check_source"): None, (package, "declared_version"): "1.0.1", (package, "export"): None, (package, "marked_gmp"): None, (build, "acquire"): None, (sources, "fetch_all"): None,
                 (scan, "check_recorded"): None, (scan, "check"): {}, (package, "compile_offline"): reached}
        quiet.update(stubs.get("other", {}))
        with contextlib.ExitStack() as held, contextlib.redirect_stdout(io.StringIO()):
            held.enter_context(mock.patch.object(sys, "argv", argv))
            made = {name: held.enter_context(mock.patch.object(module, name, side_effect=value) if callable(value) else mock.patch.object(module, name, return_value=value)) for (module, name), value in quiet.items()}
            try:
                package.main()
            except (Reached, SystemExit) as e:
                return e, made
        self.fail("packaging came to its end")

    def test_with_every_check_silent_it_comes_to_the_compile_step(self):
        end, made = self.main()
        self.assertIsInstance(end, Reached)
        (evidence, checkout), _named = made["check"].call_args
        self.assertIsInstance(evidence, sources.Sources)
        self.assertEqual((checkout, evidence.fetched), (os.path.join(self.dir, "source"), os.path.join(self.dir, "downloads", package.NOTICES)))

    def test_inputs_that_nobody_read_end_it_before_anything_is_made(self):
        end, made = self.main(other={(scan, "check_recorded"): refuse})
        self.assertEqual(str(end), "package: the check refused")
        self.assertFalse(os.path.exists(os.path.join(self.dir, "build")))
        made["acquire"].assert_not_called()

    def test_a_lead_without_an_answer_ends_it_before_anything_is_compiled(self):
        end, made = self.main(other={(scan, "check"): refuse})
        self.assertEqual(str(end), "package: the check refused")
        made["compile_offline"].assert_not_called()

    def test_an_absent_work_in_the_linkers_map_ends_it(self):
        out, tree = os.path.join(self.dir, "out"), os.path.join(self.dir, "tree")
        os.makedirs(tree)
        for name, text in (("plan.json", "{}"), ("build-info.json", '{"tools": {}}'), ("nokori.map", "the program's map"), ("launcher.map", "the launcher's map")):
            write_text(os.path.join(out, name), text)
        assemble = lambda: package.assemble(tree, "linux-x64", "v1.0.1", "candidate", self.dir, "0" * 40, "0" * 40, self.dir, out, "source")
        with mock.patch.multiple(inventory, observe=lambda *_a: {}, objects_table=lambda *_a: "", observed_table=lambda *_a: "", check_observed=reached):
            with mock.patch.object(inventory, "check_absent") as asked, self.assertRaises(Reached):
                assemble()
            self.assertEqual([c.args[0] for c in asked.call_args_list], ["the program's map"])
            with mock.patch.object(inventory, "check_absent", refuse):
                self.refused("the check refused", assemble)
        self.assertEqual(os.listdir(tree), [])


class Archives(Case):
    """What reads a finished archive: the runner that built it, and the collection."""

    def test_the_runner_compares_with_the_notices_of_the_sources(self):
        name = package.asset_name("v1.0.1", "linux-x64")
        write_text(os.path.join(self.dir, name), "an archive")
        a = types.SimpleNamespace(archive=os.path.join(self.dir, name), tag="v1.0.1", source=self.dir, build=self.dir, downloads=self.dir, state="candidate", source_sha="1" * 40, tooling_sha="2" * 40, run="{}")
        fetched, expected = os.path.join(self.dir, package.NOTICES), object()
        with mock.patch.object(check, "host_target", lambda: "linux-x64"), mock.patch.object(package, "check_source"), mock.patch.object(archive, "unpack"), mock.patch.object(sources, "fetch_all") as fetch, \
                mock.patch.object(verify, "Notices", return_value=expected) as made, mock.patch.object(verify, "check_tree", return_value=({}, {})) as compared, mock.patch.object(check.controls, "run_controls", side_effect=reached) as planted, \
                self.assertRaises(Reached):
            check.check(a, self.dir)
        fetch.assert_called_once_with(fetched)
        tree = made.call_args.args[0]
        self.assertEqual(made.call_args.args[1:], ("linux-x64", "1.0.1", self.dir, fetched))
        self.assertEqual((compared.call_args.args[0], compared.call_args.args[-1]), (tree, expected))
        self.assertIs(planted.call_args.args[-1], expected)

    def examined(self, change=lambda tree: None):
        """The collection's reading of an archive of the stand-in world, without the checks that need a real program."""
        with tempfile.TemporaryDirectory() as d, upstream.world(os.path.join(d, "world")) as (fetched, tree, checkout):
            change(tree)
            path = os.path.join(d, "a.tar.gz")
            archive.pack(tree, path)
            given = {"tag": "v1.0.1", "state": "candidate", "source_sha": "1" * 40, "tooling_sha": "2" * 40}
            none = lambda *_a: None
            with mock.patch.multiple(verify, check_program=none, check_trust=none, check_sources=none, check_signatures=none, check_info=lambda *_a: {"sha256": {}, "tools": {}}), mock.patch.object(build, "check_tools", none):
                return collect.examine_with(checkout, given, fetched)(path, "linux-x64")

    def test_the_collection_reads_the_notices_against_their_sources(self):
        self.assertRegex(self.examined()[2], "^[0-9a-f]{64}$")
        self.refused("works/decaf/LICENSE.txt is not there", self.examined, lambda tree: os.remove(os.path.join(tree, "licenses/works/decaf/LICENSE.txt")))

    def test_an_archive_without_a_source_is_refused_with_its_name(self):
        for name in (pins.GMP_SOURCE, "packages/http-client-0.7.19.tar.gz", "packages/http-client-0.7.19.cabal"):
            with self.subTest(name):
                self.refused("missing from the archive: licenses/sources/" + name, self.examined, lambda tree: os.remove(os.path.join(tree, "licenses/sources", name)))


if __name__ == "__main__":
    unittest.main()
