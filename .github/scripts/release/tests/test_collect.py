import copy
import io
import json
import os
import tarfile
import tempfile
import unittest

import collect
import package
import verify
from common import TARGETS, Refused, sha256_bytes, sha256_file

SOURCE, TOOLING = "a" * 40, "b" * 40
RUN = {"repository": "o/r", "run": 7, "attempt": 1, "mode": "build"}
EXPECTED = {"tag": "v1.0.0", "state": "candidate", "source_sha": SOURCE, "tooling_sha": TOOLING, "run": RUN}


def make_archive(path, target, source=SOURCE):
    files = {verify.LAUNCHER: b"l" + target.encode(), verify.PROGRAM: b"p" + target.encode(), verify.BUNDLE: b"c",
             "licenses/BUILD-INFO.json": json.dumps({"target": target, "source_sha": source, "tooling_sha": TOOLING}).encode()}
    with tarfile.open(path, "w:gz") as t:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return {n: sha256_bytes(files[n]) for n in (verify.LAUNCHER, verify.PROGRAM, verify.BUNDLE)}


def make_input(directory):
    """What four good jobs leave."""
    for target in TARGETS:
        os.makedirs(os.path.join(directory, target))
        name = package.asset_name("v1.0.0", target)
        path = os.path.join(directory, target, name)
        programs = make_archive(path, target)
        receipt = dict(copy.deepcopy(EXPECTED), product="nokori-meter", target=target, archive=name, sha256=sha256_file(path), programs=programs,
                       checks={"controls": 30, "suite": 616, "relinked": True, "runtime": {"launcher": 5}})
        with open(path + ".receipt.json", "w") as f:
            json.dump(receipt, f)


class Collect(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.input, self.bundle = os.path.join(d.name, "in"), os.path.join(d.name, "bundle")
        make_input(self.input)

    def collect(self, **other):
        return collect.collect(self.input, self.bundle, os.path.join(self.dir, "evidence"), dict(EXPECTED, **other))

    def file(self, target, end=""):
        return os.path.join(self.input, target, package.asset_name("v1.0.0", target) + end)

    def receipt(self, target, change):
        path = self.file(target, ".receipt.json")
        with open(path) as f:
            held = json.load(f)
        change(held)
        with open(path, "w") as f:
            json.dump(held, f)

    def refused(self, says, **other):
        with self.assertRaises(Refused) as e:
            self.collect(**other)
        self.assertIn(says, str(e.exception))
        self.assertFalse(os.path.exists(self.bundle))

    def test_makes_the_five_files(self):
        summary = self.collect()
        self.assertEqual(sorted(os.listdir(self.bundle)), sorted(["SHA256SUMS"] + ["nokori-meter-v1.0.0-%s.tar.gz" % t for t in ("macos-arm64", "macos-x64", "linux-arm64", "linux-x64")]))
        with open(os.path.join(self.bundle, "SHA256SUMS")) as f:
            lines = f.read().splitlines()
        self.assertEqual(len(lines), 4)
        self.assertEqual(lines[0], "%s  nokori-meter-v1.0.0-linux-arm64.tar.gz" % sha256_file(self.file("linux-arm64")))
        self.assertEqual(summary["manifest_sha256"], sha256_file(os.path.join(self.bundle, "SHA256SUMS")))

    def test_refuses_a_missing_target(self):
        for f in os.listdir(os.path.join(self.input, "macos-x64")):
            os.remove(os.path.join(self.input, "macos-x64", f))
        self.refused("macos-x64 left nothing")
        os.rmdir(os.path.join(self.input, "macos-x64"))
        self.refused("exactly")

    def test_refuses_more_than_was_asked_for(self):
        os.mkdir(os.path.join(self.input, "windows-x64"))
        self.refused("windows-x64")
        os.rmdir(os.path.join(self.input, "windows-x64"))
        open(os.path.join(self.input, "linux-x64", "more"), "w").close()
        self.refused("linux-x64 left")

    def test_refuses_an_archive_without_a_receipt(self):
        os.remove(self.file("linux-x64", ".receipt.json"))
        self.refused("linux-x64 left")

    def test_refuses_receipts_of_something_else(self):
        changes = {"attempt": lambda r: r["run"].update(attempt=2), "run": lambda r: r["run"].update(run=6), "repository": lambda r: r["run"].update(repository="o/fork"),
                   "mode": lambda r: r["run"].update(mode="build-and-attach"), "source_sha": lambda r: r.update(source_sha="c" * 40), "tooling_sha": lambda r: r.update(tooling_sha="c" * 40),
                   "state": lambda r: r.update(state="tagged"), "tag": lambda r: r.update(tag="v1.0.1"), "target": lambda r: r.update(target="linux-x64"),
                   "product": lambda r: r.update(product="other"), "no run": lambda r: r.pop("run")}
        for name, change in changes.items():
            with self.subTest(name):
                held = open(self.file("linux-arm64", ".receipt.json")).read()
                self.receipt("linux-arm64", change)
                self.refused("about something else")
                with open(self.file("linux-arm64", ".receipt.json"), "w") as f:
                    f.write(held)

    def test_refuses_receipts_that_show_no_checks(self):
        for name, change in {"none": lambda r: r.pop("checks"), "no controls": lambda r: r["checks"].update(controls=0), "no suite": lambda r: r["checks"].pop("suite"),
                             "true is no number": lambda r: r["checks"].update(suite=True), "not relinked": lambda r: r["checks"].update(relinked="yes"),
                             "nothing run": lambda r: r["checks"].update(runtime={})}.items():
            with self.subTest(name):
                held = open(self.file("linux-arm64", ".receipt.json")).read()
                self.receipt("linux-arm64", change)
                self.refused("does not say what was checked")
                with open(self.file("linux-arm64", ".receipt.json"), "w") as f:
                    f.write(held)

    def test_refuses_changed_bytes(self):
        with open(self.file("macos-arm64"), "ab") as f:
            f.write(b"x")
        self.refused("not the one that was checked")

    def test_refuses_other_programs_than_the_receipt_names(self):
        self.receipt("macos-arm64", lambda r: r["programs"].update({verify.PROGRAM: "0" * 64}))
        self.refused("not those of its receipt")

    def test_refuses_an_archive_that_says_it_is_another(self):
        programs = make_archive(self.file("macos-arm64"), "macos-arm64", source="d" * 40)
        self.receipt("macos-arm64", lambda r: r.update(sha256=sha256_file(self.file("macos-arm64")), programs=programs))
        self.refused("says it is another build")

    def test_refuses_a_receipt_that_is_no_json(self):
        for text in ("", "{", "[]", "null", "NaN"):
            with self.subTest(text):
                with open(self.file("linux-x64", ".receipt.json"), "w") as f:
                    f.write(text)
                with self.assertRaises(Refused):
                    self.collect()

    def test_refuses_to_replace_a_bundle(self):
        self.collect()
        with self.assertRaises(FileExistsError):
            self.collect()


class Manifest(unittest.TestCase):
    GOOD = collect.manifest({package.asset_name("v1.0.0", t): sha256_bytes(t.encode()) for t in TARGETS})

    def test_reads_its_own_form(self):
        self.assertEqual(len(collect.read_manifest(self.GOOD, "v1.0.0")), 4)

    def test_refuses_every_other_form(self):
        first = self.GOOD.splitlines(True)[0]
        for name, text in {"nothing": "", "a line less": self.GOOD.replace(first, ""), "a line twice": self.GOOD + first, "itself": self.GOOD + "%s  SHA256SUMS\n" % ("0" * 64),
                           "one space": self.GOOD.replace("  ", " "), "binary mark": self.GOOD.replace("  ", " *"), "upper case": self.GOOD.upper(), "a path": self.GOOD.replace("  nokori", "  ./nokori"),
                           "other order": "".join(reversed(self.GOOD.splitlines(True))), "no last line end": self.GOOD[:-1], "CRLF": self.GOOD.replace("\n", "\r\n"), "other tag": self.GOOD.replace("v1.0.0", "v1.0.1")}.items():
            with self.subTest(name), self.assertRaises(Refused):
                collect.read_manifest(text, "v1.0.0")


if __name__ == "__main__":
    unittest.main()
