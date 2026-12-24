"""Nothing that was not compared is unpacked or run. The program here leaves a mark when it runs."""

import argparse
import json
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

import archive
import collect
import package
import published
import verify
from common import TARGETS, Refused, host_target, sha256_file, write_text
from test_published import HELD

TAG, VERSION, REPO = "v1.0.1", "1.0.1", "o/r"
PROGRAM = '#!/bin/sh\n[ "$1" = --version ] || exit 9\necho x >> "$HOME/ran"\necho "nokori 1.0.1"\n'


class Case(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = os.path.realpath(d.name)
        self.name = package.asset_name(TAG, host_target())
        self.kept = self.release("kept", PROGRAM)
        self.source = self.release("served", PROGRAM)
        for patch in (mock.patch.object(verify, "check_program", lambda *_: None), mock.patch.object(published.Install, "try_out", lambda *_: None)):
            patch.start()
            self.addCleanup(patch.stop)
        self.tools = os.path.join(self.dir, "tools")
        os.mkdir(self.tools)
        a = argparse.Namespace(repo=REPO, tag=TAG, source=self.dir, manifest=self.kept, tools=self.tools)
        os.mkdir(os.path.join(self.dir, "scratch"))
        self.install = published.Install(a, os.path.join(self.dir, "scratch"), {"published_at": "2026-12-23T00:00:00Z"}, lambda *_: None)
        self.blocks = ["version=1.0.1\n: curl ; cp '%s'/* .\ndirectory=$HOME/.local/opt/nokori-meter-$version\n" % os.path.join(self.dir, "served"),
                       'mkdir -p "$HOME/.local/opt" && mkdir "$directory" && tar -xzf %s -C "$directory"\n' % self.name,
                       'mkdir -p "$HOME/.local/bin" && ln -s "$directory/bin/nokori" "$HOME/.local/bin/nokori"\n', '"$HOME/.local/bin/nokori" --version\n']
        self.install.documented = lambda _where: list(self.blocks)

    def release(self, directory, program, also=""):
        """The files of a release, which agree with each other; returns the checksum of SHA256SUMS."""
        base, tree = os.path.join(self.dir, directory), os.path.join(self.dir, "tree")
        shutil.rmtree(base, ignore_errors=True)
        shutil.rmtree(tree, ignore_errors=True)
        os.makedirs(base)
        write_text(os.path.join(tree, verify.LAUNCHER), program)
        write_text(os.path.join(tree, verify.PROGRAM), "program" + also)
        os.chmod(os.path.join(tree, verify.LAUNCHER), 0o755)
        digests = {}
        for target in TARGETS:
            name = package.asset_name(TAG, target)
            path = os.path.join(base, name)
            if name == self.name:
                archive.pack(tree, path)
            else:
                write_text(path, target)
            digests[name] = sha256_file(path)
        write_text(os.path.join(base, "SHA256SUMS"), collect.manifest(digests))
        return sha256_file(os.path.join(base, "SHA256SUMS"))

    def ran(self):
        return [os.path.join(d, f) for d, _b, files in os.walk(self.install.scratch) for f in files if f == "ran"]

    def unpacked(self):
        return [d for d, _b, _f in os.walk(self.install.scratch) if d.endswith(("/opt/nokori-meter-1.0.1", "/trusted"))]

    def refused(self, says, action, unpacked=None):
        with self.assertRaises(Refused) as e:
            action()
        self.assertIn(says, str(e.exception))
        self.assertEqual(self.ran(), [], "something ran before it was compared")
        if unpacked is not None:
            self.assertEqual(len(self.unpacked()), unpacked)


class ByHand(Case):
    def test_a_good_release(self):
        result = self.install.by_hand()
        self.assertEqual((result["state"], len(self.ran())), ("passed", 1))

    def test_files_that_agree_with_each_other_but_are_not_the_kept_ones(self):
        self.assertNotEqual(self.release("served", PROGRAM, also=" changed"), self.kept)
        self.refused("SHA256SUMS downloads as another file than the kept one", self.install.by_hand, unpacked=0)

    def test_an_archive_that_is_not_what_the_kept_checksums_say(self):
        with open(os.path.join(self.dir, "served", self.name), "ab") as f:
            f.write(b"x")
        self.refused("downloads as another file than the kept checksums say", self.install.by_hand, unpacked=0)

    def test_an_installation_that_is_not_the_archive(self):
        self.blocks[1] = self.blocks[1].rstrip("\n") + ' && echo "# more" >> "$directory/bin/nokori"\n'
        self.refused("installed something else than the archive: bin/nokori", self.install.by_hand)

    def test_a_link_to_something_else(self):
        self.blocks[2] = 'mkdir -p "$HOME/.local/bin" && ln -s /bin/echo "$HOME/.local/bin/nokori"\n'
        self.refused("the guide links", self.install.by_hand)

    def test_a_block_that_breaks_in_the_middle(self):
        for number, block in ((0, "version=1.0.1\n: curl ; false && true\n"), (1, "false && tar x\n"), (2, "false | true; false\n")):
            with self.subTest(number):
                self.setUp()
                self.blocks[number] = block
                self.refused("the documented commands ended with status 1", self.install.by_hand)

    def test_a_guide_that_runs_the_program_too_early(self):
        for number, block in ((0, self.blocks[0] + '"$directory/bin/nokori"\n'), (1, self.blocks[1] + '"$directory/bin/nokori" --version\n')):
            with self.subTest(number):
                self.setUp()
                self.blocks[number] = block
                self.refused("", self.install.by_hand, unpacked=0)
        self.setUp()
        self.blocks = self.blocks[:1] + ["".join(self.blocks[1:])]
        self.refused("in 2 blocks, not in four", self.install.by_hand, unpacked=0)

    def test_nothing_of_this_process_reaches_a_block(self):
        with mock.patch.dict(os.environ, {"NOKORI_TEST_LEAK": "x"}):
            self.blocks[0] += 'test -z "$NOKORI_TEST_LEAK"\n'
            self.install.by_hand()


class Mise(Case):
    """A mise that says what the test tells it to."""

    def setUp(self):
        super().setUp()
        self.install.trusted = published.contents(os.path.join(self.dir, "tree"))
        self.home = self.install.fresh("mise")
        self.place = os.path.join(self.home, "installs/nokori/1.0.1")
        shutil.copytree(os.path.join(self.dir, "tree"), self.place)
        write_text(os.path.join(self.place, ".mise.backend"), "its own note\n")
        self.says()

    def says(self, version=VERSION, tool="github:o/r[api_url=x]", ls=0, which=0, found=None, place=None, installed=True):
        listed = json.dumps({tool: [{"version": version, "install_path": place or self.place, "installed": installed}]})
        script = "#!/bin/sh\ncase $1 in\nls) echo '%s'; exit %d;;\nwhich) echo '%s'; exit %d;;\nesac\nexit 9\n" % (listed, ls, found or os.path.join(self.place, verify.LAUNCHER), which)
        write_text(os.path.join(self.tools, "mise"), script)
        os.chmod(os.path.join(self.tools, "mise"), 0o755)

    def lately(self):
        """The time of a publication an hour ago."""
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 3600))

    def go(self):
        self.install.installed_by_mise(self.home, "mise")

    def test_a_good_installation(self):
        self.go()
        self.assertEqual(len(self.ran()), 1)

    def test_a_substituted_installation_with_the_right_version_does_not_run(self):
        write_text(os.path.join(self.place, verify.LAUNCHER), PROGRAM + "# another one\n")
        os.chmod(os.path.join(self.place, verify.LAUNCHER), 0o755)
        self.refused("installed something else than the archive: bin/nokori", self.go)

    def test_a_file_more_or_less(self):
        write_text(os.path.join(self.place, "bin/more"), "x")
        self.refused("something else than the archive: bin/more", self.go)
        os.remove(os.path.join(self.place, "bin/more"))
        os.remove(os.path.join(self.place, verify.PROGRAM))
        self.refused("something else than the archive: " + verify.PROGRAM, self.go)

    def test_a_question_that_fails_with_a_plausible_answer(self):
        self.says(ls=1)
        self.refused("mise ls --json ended with status 1", self.go)
        self.says(which=1)
        self.refused("mise which nokori ended with status 1", self.go)

    def test_other_answers(self):
        for how, says in ((dict(version="0.9.0"), "mise chose the release 0.9.0"), (dict(tool="github:o/other"), "mise installed github:o/other"), (dict(installed=False), "mise chose"), (dict(found="/bin/echo"), "mise finds nokori at"),
                          (dict(place="/usr"), "outside of its own directory"), (dict(place=os.path.join(self.dir, "tree")), "outside of its own directory")):
            with self.subTest(how):
                self.says(**how)
                self.refused(says, self.go)

    def unpinned(self, *answers, waive=False):
        """The whole route of the command without a version; `answers` are what it says each time: (status, output)."""
        given = iter(answers)
        self.install.release = {"published_at": self.lately()}
        with mock.patch.object(self.install, "one_command", lambda _where: "mise use -g github:o/r"), mock.patch.object(self.install, "mise", lambda *_a: (self.home,) + next(given)):
            return self.install.unpinned(waive)

    def test_only_a_refusal_for_the_age_of_this_release_is_pending(self):
        self.assertEqual(self.unpinned((1, HELD))["state"], "pending")
        self.assertEqual(self.ran(), [])
        self.assertEqual(self.unpinned((1, HELD), (0, ""), waive=True)["state"], "passed, not as written")
        self.assertEqual(self.unpinned((0, ""))["state"], "passed")

    def test_an_older_release_that_mise_installs_instead_is_a_failure(self):
        # It offers what is old enough, without a word about the newer one. An hour after the publication this is no refusal.
        self.says(version="0.9.0")
        for waive in (False, True):
            self.refused("mise chose the release 0.9.0, not 1.0.1", lambda: self.unpinned((0, ""), waive=waive))
        self.refused("mise chose the release 0.9.0, not 1.0.1", lambda: self.unpinned((1, HELD), (0, ""), waive=True))
        self.refused("mise holds back 0.9.0", lambda: self.unpinned((1, HELD.replace("being 1.0.1", "being 0.9.0"))))

    def test_a_newer_release_is_a_failure_for_a_correction_of_an_older_one(self):
        # What --not-latest publishes is never what the command without a version installs.
        self.says(version="2.0.0")
        self.refused("mise chose the release 2.0.0, not 1.0.1", lambda: self.unpinned((0, "")))

    def test_nothing_is_compared_with_nothing(self):
        self.install.trusted = None
        self.refused("there is nothing to compare with", self.go)


if __name__ == "__main__":
    unittest.main()
