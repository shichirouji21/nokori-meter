import os
import tempfile
import unittest

import collect
import github
import package
from common import TARGETS, Refused, sha256_bytes
from fake_github import FakeGitHub

COMMIT, OTHER, TAG = "a" * 40, "b" * 40, "v1.0.1"
NAMES = sorted([package.asset_name(TAG, t) for t in TARGETS] + ["SHA256SUMS"])


class Case(unittest.TestCase):
    def setUp(self):
        self.hub = FakeGitHub()
        self.addCleanup(self.hub.close)
        self.api = github.GitHub("o/r", "made-up-token", self.hub.url, self.hub.url)
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.bundle = d.name
        held = {package.asset_name(TAG, t): ("archive for " + t).encode() for t in TARGETS}
        for name, data in held.items():
            self.write(name, data)
        self.write("SHA256SUMS", collect.manifest({n: sha256_bytes(d) for n, d in held.items()}).encode())

    def write(self, name, data):
        with open(os.path.join(self.bundle, name), "wb") as f:
            f.write(data)

    def bytes_of(self, name):
        with open(os.path.join(self.bundle, name), "rb") as f:
            return f.read()

    def posts(self):
        return [p for m, p, _t in self.hub.log if m == "POST"]

    def refused(self, says, action, *args, **kwargs):
        with self.assertRaises(Refused) as e:
            action(*args, **kwargs)
        self.assertIn(says, str(e.exception))
        return str(e.exception)


class Tag(Case):
    def test_an_annotated_tag_is_peeled(self):
        self.hub.tag(TAG, COMMIT)
        self.assertEqual(self.api.commit(TAG), COMMIT)

    def test_a_tag_of_a_tag_is_peeled(self):
        self.hub.tag(TAG, COMMIT)
        self.hub.tags["c" * 40] = self.hub.refs[TAG]
        self.hub.refs[TAG] = {"type": "tag", "sha": "c" * 40}
        self.assertEqual(self.api.commit(TAG), COMMIT)

    def test_refusals(self):
        self.refused("answers 404", self.api.commit, TAG)
        self.hub.tag(TAG, COMMIT, annotated=False)
        self.refused("not an annotated tag", self.api.commit, TAG)
        self.hub.tags["d" * 40] = {"type": "tree", "sha": COMMIT}
        self.hub.refs[TAG] = {"type": "tag", "sha": "d" * 40}
        self.refused("names a tree", self.api.commit, TAG)
        for tag in ("1.0.1", "v1.0", "v1.0.1-rc1", "v1.0.1/../v2", "", "v1.0.1\n"):
            with self.subTest(tag):
                self.refused("not a release tag", self.api.commit, tag)


class Draft(Case):
    def setUp(self):
        super().setUp()
        self.hub.tag(TAG, COMMIT)

    def test_finds_the_empty_draft_on_a_later_page(self):
        for n in range(230):
            self.hub.release("v0.%d.0" % n, draft=False)
        wanted = self.hub.release(TAG)
        self.assertEqual(self.api.draft(TAG, COMMIT), wanted["id"])

    def test_refuses_two_even_when_the_second_is_far_behind(self):
        self.hub.release(TAG)
        for n in range(230):
            self.hub.release("v0.%d.0" % n, draft=False)
        self.hub.release(TAG)
        self.refused("2 releases for v1.0.1", self.api.draft, TAG, COMMIT)

    def test_refuses_none(self):
        self.refused("0 releases for v1.0.1", self.api.draft, TAG, COMMIT)

    def test_a_failed_page_is_not_the_end_of_the_list(self):
        self.hub.release(TAG)
        for status, body in ((500, b"{}"), (403, b"rate limit"), (200, b"<html>"), (200, b"{}")):
            with self.subTest(status=status, body=body):
                self.hub.fault = {("GET", r"releases\?.*page=2"): lambda h, n: h.answer(status, body) or True}
                with self.assertRaises(Refused):
                    self.api.draft(TAG, COMMIT)

    def test_refuses_what_is_no_empty_draft(self):
        cases = {"published": dict(draft=False), "immutable": dict(immutable=True), "prerelease": dict(prerelease=True)}
        for name, state in cases.items():
            with self.subTest(name):
                self.hub.releases = []
                self.hub.release(TAG, **state)
                with self.assertRaises(Refused):
                    self.api.draft(TAG, COMMIT)
        self.hub.releases = []
        self.hub.asset(self.hub.release(TAG), "x", b"x", state="starter")
        self.refused("holds x; expected: nothing", self.api.draft, TAG, COMMIT)

    def test_refuses_another_commit(self):
        self.hub.release(TAG)
        self.refused("names the commit " + COMMIT, self.api.draft, TAG, OTHER)


class Attach(Case):
    def setUp(self):
        super().setUp()
        self.hub.tag(TAG, COMMIT)
        self.release = self.hub.release(TAG)
        self.id = self.release["id"]

    def attach(self):
        self.api.attach(TAG, COMMIT, self.id, self.bundle, say=lambda _: None)

    def test_sends_each_file_once_and_reads_them_back(self):
        self.attach()
        self.assertEqual(sorted(a["name"] for a in self.release["assets"]), NAMES)
        self.assertEqual(len(self.posts()), 4)
        self.assertEqual(sum(1 for m, p, _t in self.hub.log if p.startswith("/storage/")), 4)
        self.assertTrue(self.release["draft"])

    def test_the_token_does_not_follow_a_redirect(self):
        self.attach()
        self.assertEqual({t for _m, p, t in self.hub.log if p.startswith("/storage/")}, {False})
        self.assertEqual({t for _m, p, t in self.hub.log if not p.startswith("/storage/")}, {True})

    def test_writes_nothing_when_something_is_wrong_before(self):
        def published(): self.release["draft"] = False
        def moved(): self.hub.tag(TAG, OTHER)
        def filled(): self.hub.asset(self.release, "SHA256SUMS", b"x")
        def renamed(): self.release["tag_name"] = "v1.0.2"
        def changed(): self.write(NAMES[1], b"other")
        def extra(): self.write("more", b"")
        def fewer(): os.remove(os.path.join(self.bundle, NAMES[2]))
        for change in (published, moved, filled, renamed, changed, extra, fewer):
            with self.subTest(change.__name__):
                self.setUp()
                change()
                with self.assertRaises(Refused):
                    self.attach()
                self.assertEqual(self.posts(), [])

    def test_stops_when_somebody_else_changes_something_between_two_files(self):
        def published(): self.release["draft"] = False
        def moved(): self.hub.tag(TAG, OTHER)
        def added(): self.hub.asset(self.release, "foreign", b"x")
        def removed(): self.release["assets"].clear()
        def replaced(): self.release["assets"][0]["digest"] = "sha256:" + "0" * 64
        for change in (published, moved, added, removed, replaced):
            with self.subTest(change.__name__):
                self.setUp()
                done = []

                def before(method, _path):
                    if len(self.posts()) == 2 and method == "GET" and not done:
                        done.append(1)
                        change()
                self.hub.before = before
                with self.assertRaises(Refused):
                    self.attach()
                self.assertEqual(len(self.posts()), 2)

    def test_an_unclear_answer_to_a_write_ends_it_and_shows_what_is_there(self):
        def cut(h, _n):
            h.connection.close()
            return True
        answers = {"server error": lambda h, n: n == 3 and (h.answer(502, b"") or True), "no answer": lambda h, n: n == 3 and cut(h, n),
                   "exists already": lambda h, n: n == 3 and (h.answer(422, b"{}") or True), "accepted, not created": lambda h, n: n == 3 and (h.answer(202, b"{}") or True)}
        for name, fault in answers.items():
            with self.subTest(name):
                self.setUp()
                self.hub.fault = {("POST", "assets"): fault}
                text = self.refused("Nothing was tried again. It holds: " + NAMES[0], self.attach)
                self.assertIn(NAMES[1], text)
                self.assertEqual(len(self.posts()), 3)
                self.assertEqual(len(self.release["assets"]), 2)

    def test_a_file_that_GitHub_stored_differently_is_refused(self):
        for more in ({"digest": "sha256:" + "0" * 64}, {"digest": None}, {"state": "starter"}):
            with self.subTest(more):
                self.setUp()

                def stored(h, _n):
                    self.hub.asset(self.release, NAMES[0], b"x", **more)
                    return h.answer(201, b"{}") or True
                self.hub.fault = {("POST", "assets"): stored}
                self.refused("not sha256:", self.attach)
                self.assertEqual(len(self.posts()), 1)

    def test_a_download_that_differs_is_refused_although_the_digest_is_right(self):
        self.hub.fault = {("GET", "/storage/"): lambda h, n: n == 4 and (h.answer(200, b"other") or True)}
        self.refused("downloads with the checksum", self.attach)


class Compare(Case):
    def setUp(self):
        super().setUp()
        self.hub.tag(TAG, COMMIT)
        self.release = self.hub.release(TAG)
        for name in NAMES:
            self.hub.asset(self.release, name, self.bytes_of(name))

    def compare(self, draft):
        self.api.compare(TAG, COMMIT, self.release["id"], self.bundle, draft, say=lambda _: None)

    def test_knows_a_draft_from_a_public_release(self):
        self.compare(draft=True)
        self.refused("still a draft", self.compare, draft=False)
        self.release["draft"] = False
        self.compare(draft=False)
        self.refused("published; its files are final", self.compare, draft=True)
        self.assertEqual(self.posts(), [])

    def test_a_release_that_agrees_with_itself_is_not_enough(self):
        # Another archive and a SHA256SUMS that fits it: only the kept bundle shows the difference.
        other = b"another archive"
        digests = {n: sha256_bytes(self.bytes_of(n)) for n in NAMES if n != "SHA256SUMS"}
        digests[NAMES[1]] = sha256_bytes(other)
        self.release["assets"].clear()
        for name in NAMES:
            self.hub.asset(self.release, name, other if name == NAMES[1] else collect.manifest(digests).encode() if name == "SHA256SUMS" else self.bytes_of(name))
        with self.assertRaises(Refused):
            self.compare(draft=True)


class Run(Case):
    TOOLING, DAY = "e" * 40, "2026-12-23"

    def setUp(self):
        super().setUp()
        self.runs = []
        self.hub.fault = {("GET", "actions/workflows/release-binaries.yml/runs"): lambda h, _n: h.answer(200, {"workflow_runs": self.runs if h.path.endswith("&page=1") else []}) or True,
                          ("GET", r"actions/runs/\d+$"): lambda h, _n: h.answer(200, next(r for r in self.runs if str(r["id"]) == h.path.rsplit("/", 1)[1])) or True}

    def started(self, id, **more):
        r = dict({"id": id, "run_attempt": 1, "path": ".github/workflows/release-binaries.yml", "event": "workflow_dispatch", "head_sha": COMMIT, "head_branch": TAG, "status": "queued", "conclusion": None,
                  "display_title": github.title_of(self.INPUTS), "created_at": "2026-12-23T10:00:05Z", "repository": {"full_name": "o/r"}}, **more)
        self.runs.insert(0, r)
        return r

    INPUTS = {"action": "verify-published", "release_tag": TAG, "expected_source_sha": COMMIT, "expected_tooling_sha": "e" * 40, "expected_release_id": "", "expected_manifest_sha256": "d" * 64, "waive_age": "false"}
    INPUTS["request"] = github.request_of("0123abcd", INPUTS)

    def find(self, run_id):
        return self.api.run(self.INPUTS, COMMIT, TAG, run_id)

    def listed(self):
        return [r["id"] for r in self.api.runs(self.INPUTS, self.DAY)]

    def test_a_run_with_one_other_input_is_another_run(self):
        self.started(7)
        for name in github.INPUTS:
            with self.subTest(name):
                other = dict(self.INPUTS, **{name: "other"})
                self.started(8, display_title=github.title_of(dict(other, request=github.request_of("0123abcd", other))))
                self.assertEqual(self.listed(), [7])
                self.refused("run 8 is", self.find, "8")
                self.runs.pop(0)

    def test_finds_the_run_among_newer_ones(self):
        self.started(7)
        self.started(8, display_title="candidate " + COMMIT)
        self.assertEqual(self.listed(), [7])
        self.assertEqual((self.find("7")["id"], self.find(7)["id"]), (7, 7))

    def test_lists_none_and_two(self):
        self.assertEqual(self.listed(), [])
        self.started(7)
        self.started(8, head_sha=OTHER)
        self.assertEqual(self.listed(), [8, 7])

    def test_a_list_that_cannot_be_read_is_not_an_empty_one(self):
        self.started(7)
        for status, body in ((500, {}), (200, []), (200, {}), (200, {"workflow_runs": None}), (200, b"x")):
            with self.subTest(status=status, body=body), self.assertRaises(Refused):
                self.hub.fault[("GET", "actions/workflows/release-binaries.yml/runs")] = lambda h, _n: h.answer(status, body) or True
                self.listed()
        self.hub.fault[("GET", "actions/workflows/release-binaries.yml/runs")] = lambda h, _n: h.answer(200, {"workflow_runs": self.runs}) or True
        self.refused("does not end", self.listed)

    def test_refuses_another_run(self):
        for more in (dict(head_sha=OTHER), dict(head_sha=self.TOOLING), dict(head_branch="main"), dict(head_branch=None), dict(event="push"), dict(path=".github/workflows/ci.yml"), dict(display_title="candidate " + COMMIT), dict(repository={"full_name": "o/fork"})):
            with self.subTest(more):
                self.started(99, **more)
                self.refused("run 99 is", self.find, "99")
        self.refused("not the id of a run", self.find, "7; x")
        self.refused("a day like", self.api.runs, self.INPUTS, "yesterday")


if __name__ == "__main__":
    unittest.main()
