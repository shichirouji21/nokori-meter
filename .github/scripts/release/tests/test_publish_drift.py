"""Everything that a step of publish.py rests on, changed before the step, and two at work at once."""

import fcntl
import os
import unittest

import collect
import github
import publish
from common import Refused, read_text, sha256_bytes, write_text
from publisher import Case, TAG, git


class Drift(Case):
    """Everything that a step rests on, changed before the step. Then as it was, and the step works."""

    def file(self, name):
        path = os.path.join(self.w.record, name)

        def change():
            old = read_text(path)
            write_text(path, old + " ")
            return lambda: write_text(path, old)
        return change

    def value(self, holder, key, new):
        def change():
            held = holder()
            old = dict(held) if isinstance(held, dict) else getattr(held, key)
            value = new(old) if callable(new) else new
            if isinstance(held, dict):
                held[key] = value
                return lambda: (held.clear(), held.update(old))
            setattr(held, key, value)
            return lambda: setattr(held, key, old)
        return change

    def dirty(self):
        write_text(self.w.clone + "/more", "x")
        return lambda: os.remove(self.w.clone + "/more")

    def elsewhere(self):
        self.w.another("later")
        return lambda: git("reset", "-q", "--hard", self.w.commit, cwd=self.w.clone)

    def second_release(self):
        self.w.hub.releases.append(dict(self.w.hub.releases[0], id=999))
        return self.w.hub.releases.pop

    def another_tag_object(self):
        old = self.w.hub.refs[TAG]
        self.w.hub.tag(TAG, self.w.commit)
        return lambda: self.w.hub.refs.update({TAG: old})

    def no_tag(self):
        old = self.w.hub.refs.pop(TAG)
        return lambda: self.w.hub.refs.update({TAG: old})

    def another_file(self):
        release = self.w.hub.releases[0]
        self.w.hub.asset(release, "more", b"x")
        return release["assets"].pop

    def changes(self, step):
        w, hub, release = self.w, self.w.hub, lambda: self.w.hub.releases[0]
        found = {"a file in the clone": self.dirty, "another commit in the clone": self.elsewhere, "the approved programs": self.file("approved.json"), "the notes in the record": self.file("notes.md"),
                 "main": self.value(lambda: hub, "main", "b" * 40), "a new repository with the name": self.value(lambda: hub, "id", 8), "a renamed repository": self.value(lambda: w, "name", "o/renamed"), "no right to write": self.value(lambda: hub, "push", False)}
        if step == "tag":
            return found
        found.update({"another tag object for the commit": self.another_tag_object, "no tag": self.no_tag, "what the tag says": self.value(lambda: hub.said[hub.refs[TAG]["sha"]], "message", "other")})
        if step == "draft":
            return found
        found.update({"the notes of the release": self.value(release, "body", "Other."), "the name of the release": self.value(release, "name", "Other"), "a prerelease": self.value(release, "prerelease", True), "a second release for the tag": self.second_release,
                      "a draft or not": self.value(release, "draft", lambda old: not old["draft"]), "another file in the release": self.another_file})
        if self.w.held("published"):
            del found["main"]  # it may be anywhere after the publication
        if step == "publish" or self.w.held("published"):
            kept = w.held("kept")
            found.update({"a kept file": self.file(kept + "/bundle/SHA256SUMS"), "the kept collection": self.file(kept + "/collection/collection.json"), "a file of the release": self.value(lambda: release()["assets"][0], "digest", "sha256:" + "0" * 64)})
        return found

    def check_step(self, step, before, count, first=lambda: None, code=0):
        self.up_to(before)
        first()
        more = ("--latest",) if step == "publish" else ()
        changes = self.changes(step)
        self.assertEqual(len(changes), count)
        for name, change in changes.items():
            with self.subTest(name):
                back = change()
                self.refuses(step, *more)
                self.assertIsNone(self.w.held("open"))
                back()
                if step == "publish":
                    self.do("inspect")
        self.do(step, *more, code=code)

    def test_tag(self):
        self.check_step("tag", "begin", 8)

    def test_draft(self):
        self.check_step("draft", "tag", 11)

    def test_build(self):
        self.check_step("build", "draft", 17)

    def test_rerun(self):
        self.check_step("rerun", "failed", 17)

    def test_publish(self):
        self.check_step("publish", "inspect", 20)

    def test_verify(self):
        self.check_step("verify", "publish", 19)

    def test_verdict(self):
        self.check_step("verdict", "verified", 19, code=publish.INCOMPLETE)

    def test_rerun_of_a_verification(self):
        self.check_step("rerun", "verify", 19, first=self.lost_runner)

    def test_check_after_the_publication(self):
        self.check_step("check", "publish", 19)

    def test_the_comparison_without_main_is_for_what_is_public(self):
        """Asked for before the publication, it would leave out what counts then."""
        self.up_to("inspect")
        r = publish.Record(self.w.record)
        remote = publish.Remote(r, github.GitHub(r["repo"], "made-up", self.w.hub.url, self.w.hub.url))
        publish.ready(r, remote)
        with self.assertRaises(Refused) as e:
            publish.ready(r, remote, later=True)
        self.assertIn("the release is not public", str(e.exception))

    def test_a_draft_that_becomes_a_prerelease_during_the_build(self):
        self.up_to("build")
        self.do("check")
        self.w.hub.releases[0]["prerelease"] = True
        for step in ("check", "keep"):
            self.refuses(step)
        self.refuses("check", says="marked as a prerelease")

    def test_other_files_that_agree_with_each_other_and_with_the_draft(self):
        self.up_to("inspect")
        bundle = os.path.join(self.w.record, self.w.held("kept"), "bundle")
        names = sorted(n for n in os.listdir(bundle) if n != "SHA256SUMS")
        digests = {}
        for name in names:
            with open(os.path.join(bundle, name), "rb") as f:
                data = f.read()
            if name == names[0]:
                with open(os.path.join(bundle, names[1]), "rb") as f:
                    data = f.read()
                with open(os.path.join(bundle, name), "wb") as f:
                    f.write(data)
            digests[name] = sha256_bytes(data)
        write_text(os.path.join(bundle, "SHA256SUMS"), collect.manifest(digests))
        self.assertEqual(collect.check_bundle(bundle, TAG), digests)
        self.w.hub.releases[0]["assets"].clear()
        for name in names + ["SHA256SUMS"]:
            with open(os.path.join(bundle, name), "rb") as f:
                self.w.hub.asset(self.w.hub.releases[0], name, f.read())
        for step, more in (("check", ()), ("inspect", ()), ("publish", ("--latest",))):
            self.refuses(step, *more, says="the kept files changed" if step != "publish" else "")

    def test_notes_that_change_while_the_draft_is_inspected(self):
        self.up_to("inspect")
        self.w.hub.fault = {("GET", "/storage/"): lambda _h, _n: self.w.hub.releases[0].update(body="Other.")}
        self.refuses("publish", "--latest", says="other notes")
        self.assertTrue(self.w.hub.releases[0]["draft"])

    def test_main_that_moves_during_a_write_ends_the_step_and_the_write_is_recorded(self):
        self.up_to("tag")
        self.w.hub.fault = {("POST", "/releases$"): lambda _h, _n: setattr(self.w.hub, "main", "b" * 40)}
        self.do("draft", code=1, says="main is at")
        self.assertEqual((self.w.held("open"), self.w.held("release")), (None, 101))
        self.refuses("build", says="main is at")

    def test_the_publication_changes_nothing_but_the_publication(self):
        self.up_to("inspect")
        before, given, real = dict(self.w.hub.releases[0]), [], self.w.hub.write
        self.w.hub.write = lambda h, method, path, content: given.append((method, path, content)) or real(h, method, path, content)
        self.do("publish", "--latest")
        self.assertEqual(given, [("PATCH", "releases/101", {"draft": False, "make_latest": "true"})])
        after = self.w.hub.releases[0]
        self.assertEqual({k for k in after if after[k] != before.get(k)}, {"draft", "published_at", "latest"})

    def test_one_command_at_a_time(self):
        self.begin()
        with open(os.path.join(self.w.record, "lock"), "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            for step in ("tag", "check", "settle"):
                self.refuses(step, says="another publish.py is at work")
            self.do("status")
        self.do("tag")

    def test_two_records_make_one_tag(self):
        self.begin()
        first, self.w.record = self.w.record, self.w.record + "-2"
        self.begin()
        self.do("tag")
        self.w.record = first
        self.refuses("tag", says="not from this record")


if __name__ == "__main__":
    unittest.main()
