import functools
import gzip
import hashlib
import lzma
import os
import re
import tempfile
import unittest
import urllib.parse
from unittest import mock

import common
import inventory
import lock
import mapping
import pins
import sources
import upstream
from common import Refused, sha256_bytes, write_text


class Members(unittest.TestCase):
    """Reading a source archive. What cannot be read as a file is refused, and never passed over."""

    def test_a_hard_link_is_a_file(self):
        # GHC's archive has most modules of containers in this form, and Python's isfile() says no to them.
        files = {"containers-tests/Map.hs": "-- (c) Daan Leijen 2002\n", "a.hs": "x"}
        for packed in (gzip.compress, lzma.compress):
            data = packed(upstream.tar("ghc-9", files, links={"containers/Map.hs": "containers-tests/Map.hs"}))
            self.assertEqual(sources.members(data, "x"), {"containers-tests/Map.hs": b"-- (c) Daan Leijen 2002\n", "a.hs": b"x", "containers/Map.hs": b"-- (c) Daan Leijen 2002\n"})

    def test_the_code_that_writes_reads_a_hard_link_as_well(self):
        with tempfile.TemporaryDirectory() as d:
            os.mkdir(d + "/packages")
            with open(d + "/packages/x-1.tar.gz", "wb") as f:
                f.write(gzip.compress(upstream.tar("x-1", {"a.hs": "-- (c) Someone 2002\n"}, links={"b.hs": "a.hs"})))
            files = inventory.Upstream(d, d + "/packages", None).component("x", "1", ghc=False)
        self.assertEqual(inventory.notices_in_source("hackage", "x", files), "@@ a.hs\n@@ b.hs\n-- (c) Someone 2002\n\n")

    def refused(self, words, data):
        with self.assertRaises(Refused) as e:
            sources.members(data, "x")
        self.assertIn(words, str(e.exception))

    def test_other_members_are_refused(self):
        self.refused("which is no file", gzip.compress(upstream.tar("x", {"a": "1"}, other=["b"])))
        self.refused("cannot be read", gzip.compress(upstream.tar("x", {"a": "1"}, links={"b": "c"})))

    def test_a_file_that_is_there_twice_has_one_content(self):
        self.assertEqual(sources.members(gzip.compress(upstream.tar("x", {"a": "1"}, twice=[("a", "1")])), "x"), {"a": b"1"})
        self.refused("in two forms", gzip.compress(upstream.tar("x", {"a": "1"}, twice=[("a", "2")])))

    def test_what_is_no_archive_is_refused(self):
        whole = gzip.compress(upstream.tar("x", {"a": "1" * 5000}))
        for data in (b"", b"text", whole[:-20], whole[:60], gzip.compress(b""), lzma.compress(b"x")[:-4], b"\x1f\x8b" + b"\0" * 40):
            with self.subTest(data[:8]):
                self.refused("", data)
        one, other = upstream.tar("x", {"a": "1"}), upstream.tar("y", {"a": "1"})
        self.refused("top directories", gzip.compress(one[:1024] + other))


class Identity(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.dir = held.name
        os.mkdir(self.dir + "/packages")
        self.text = b"one\ntwo\nthree"
        self.package = gzip.compress(upstream.tar("a-1", {"LICENSE": "terms"}))
        self.put("text", self.text)
        self.put("packages/a-1.tar.gz", self.package)
        self.pin()

    def put(self, name, data):
        with open(os.path.join(self.dir, name), "wb") as f:
            f.write(data)

    def pin(self, **change):
        pin = pins.NoticeSource("text", "https://x", sha256_bytes(self.text), hashlib.sha1(b"blob 13\0" + self.text).hexdigest())._replace(**change)
        patched = mock.patch.object(pins, "NOTICE_SOURCES", {"text": pin})
        patched.start()
        self.addCleanup(patched.stop)

    def held(self):
        return sources.Sources(self.dir, self.dir + "/packages", self.dir + "/gmp", [lock.Package("a", "1", sha256_bytes(self.package), 0, "", "program")])

    def refused(self, words, address):
        with self.assertRaises(Refused) as e:
            self.held().text(address)
        self.assertIn(words, str(e.exception))

    def test_an_address_names_a_file_or_lines_of_it(self):
        self.assertEqual(self.held().text("text"), self.text)
        self.assertEqual(self.held().text("text::2-3"), b"two\nthree")
        self.assertEqual(self.held().text("hackage/a-1:LICENSE"), b"terms")
        for address, words in (("text::2-4", "has 3 lines"), ("text::3-2", "has 3 lines"), ("text::0-1", "no lines"), ("text::a", "no lines"), ("hackage/a-1:NOTICE", "has no file NOTICE"), ("hackage/a-2:LICENSE", "is not in the lock"), ("other", "no source has the name")):
            with self.subTest(address):
                self.refused(words, address)

    def test_another_content_is_refused_each_time_that_it_is_read(self):
        for change in (lambda: self.put("text", self.text + b"\n"), lambda: os.remove(self.dir + "/text")):
            change()
            self.refused("the source text", "text")
        self.put("packages/a-1.tar.gz", self.package + b"x")
        self.refused("the source hackage/a-1 is not the pinned one", "hackage/a-1:LICENSE")

    def test_the_file_of_a_repository_has_the_id_that_git_gives_it(self):
        self.pin(blob="0" * 40)
        self.refused("is not the file of its commit", "text")


class Fetching(unittest.TestCase):
    """A refusal says whether an address did not answer, which is a reason to try again, or gave something else."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.into, self.bin = d.name + "/into", d.name + "/bin"
        os.mkdir(self.bin)
        self.source = pins.NoticeSource("text", "https://example.invalid/text", sha256_bytes(b"right"), None)

    def fetch(self, script):
        write_text(self.bin + "/curl", "#!/bin/sh\n%s\n" % script)
        os.chmod(self.bin + "/curl", 0o755)
        with mock.patch.object(pins, "NOTICE_SOURCES", {"text": self.source}), mock.patch.dict(os.environ, PATH=self.bin + ":/usr/bin:/bin"), \
                mock.patch.object(sources, "fetch", functools.partial(common.fetch, sleep=lambda _s: None)):
            sources.fetch_all(self.into)

    def refused(self, script):
        with self.assertRaises(Refused) as e:
            self.fetch(script)
        return str(e.exception)

    # curl's last arguments are: -o FILE ADDRESS
    ANSWER = 'while [ "$1" != -o ]; do shift; done; printf %%s %s > "$2"'

    def test_no_answer_is_told_from_other_content(self):
        self.assertTrue(self.refused("exit 28").endswith("https://example.invalid/text: curl ended with 28; curl ended with 28; curl ended with 28"))
        self.assertTrue(self.refused(self.ANSWER % "wrong").endswith("; it answered with other content, " + sha256_bytes(b"wrong")))

    def test_a_good_answer_is_kept_and_not_asked_for_again(self):
        self.fetch(self.ANSWER % "right")
        self.fetch("exit 1")
        with open(self.into + "/text", "rb") as f:
            self.assertEqual(f.read(), b"right")


class Pins(unittest.TestCase):
    def test_from_where_the_texts_of_others_come(self):
        # A host is added on purpose: every build and the collecting job depend on each of them.
        self.assertEqual({urllib.parse.urlsplit(s.url).hostname for s in pins.NOTICE_SOURCES.values()}, {"downloads.haskell.org", "hackage.haskell.org", "raw.githubusercontent.com", "distfiles.alpinelinux.org"})

    def test_each_is_pinned_whole(self):
        for key, s in pins.NOTICE_SOURCES.items():
            with self.subTest(key):
                self.assertRegex(s.sha256, r"^[0-9a-f]{64}$")
                single = s.url.startswith("https://raw.githubusercontent.com/")
                self.assertEqual(bool(s.blob), single)
                if single:
                    self.assertRegex(s.url, r"^https://[^/]+/[\w.-]+/[\w.-]+/[0-9a-f]{40}/")
                    self.assertRegex(s.blob, r"^[0-9a-f]{40}$")
        self.assertEqual(len({s.file for s in pins.NOTICE_SOURCES.values()}), len(pins.NOTICE_SOURCES))

    def test_every_source_is_used_and_every_address_has_one(self):
        addresses = [a for w in mapping.WORKS for a in list(w.texts.values()) + ([w.cabal] if w.cabal else [])] + [a for a, _why in mapping.WITHOUT_TEXT.values()] + [mapping.CERTIFICATES_TEXT, mapping.SUFFIX_LIST[1], mapping.SUFFIX_TABLE]
        keys = {a.split(":")[0] for a in addresses}
        locked = {"hackage/%s-%s" % (p.name, p.version) for p in lock.read_lock()}
        self.assertEqual({k for k in keys if k not in locked} - {"gmp", "libffi"}, set(pins.NOTICE_SOURCES))
        self.assertTrue(all(re.fullmatch(r"[^:]+(:[^:]*(:\d+-\d+)?)?", a) for a in addresses))


if __name__ == "__main__":
    unittest.main()
