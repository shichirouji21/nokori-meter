"""Every write of publish.py, interrupted at every point, and every kind of answer to it."""

import json
import os
import unittest
from unittest import mock

import publish
from common import read_text, write_text
from publisher import ALL, Case, DISPATCH, Killed, TAG, WRITES


class Interrupted(Case):
    """Every write of the whole way is interrupted at the same point; then what the procedure says; then on to the end."""

    def interrupt(self, step, more, what, request, how):
        note, post = publish.Record.note, publish.post

        def noted(record, **new):
            begins, ends = new.get("open"), "open" in new and new["open"] is None
            if how == "before it is saved" and begins and begins["what"] == what or how == "before it is recorded" and ends and record["open"]["what"] == what:
                raise Killed()
            note(record, **new)
            if how == "after it is recorded" and ends and record["history"][-1]["what"] == what:
                raise Killed()

        def posted(remote, *given):
            if how == "before it is sent" and remote.r["open"]["what"] == what:
                raise Killed()
            return post(remote, *given)
        self.w.hub.lose = {"the answer is lost": ("answer", "/%s$" % request[1]), "the request is held": ("request", "/%s$" % request[1])}.get(how)
        with mock.patch.object(publish, "post", posted), mock.patch.object(publish.Record, "note", noted):
            if how in ("the answer is lost", "the request is held"):
                self.do(step, *more, code=1, says="no answer")
            else:
                with self.assertRaises(Killed):
                    self.do(step, *more)

    def whole_way(self, how, after):
        """`after` does what the procedure says for one interrupted write, and says whether the step is to be done anew."""
        self.begin()
        for name, first, step, more in self.way():
            if first:
                first()
            again = True
            for what, request in WRITES.get(name, []):
                self.interrupt(step, more, what, request, how)
                if how not in ("before it is saved", "after it is recorded"):
                    self.assertEqual(self.w.held("open")["what"], what)
                    self.nothing_goes_on()
                again = after(what)
                self.assertIsNone(self.w.held("open"))
            if again:
                self.do(step, *more, code=1 if name == "failed" else 0)
        self.assertEqual((list(self.w.hub.refs), len(self.w.hub.releases), [r["run_attempt"] for r in self.w.runs], self.w.hub.releases[0]["draft"]), ([TAG], 1, [2, 1], False))

    def nothing_goes_on(self):
        for step, more in (("tag", ()), ("draft", ()), ("build", ()), ("rerun", ()), ("wait", ()), ("keep", ()), ("inspect", ()), ("publish", ("--latest",)), ("verify", ()), ("verify", ("--waive-age",)), ("verdict", ()), ("check", ()), ("tooling", ("--commit", "b" * 40))):
            held = read_text(os.path.join(self.w.record, "release.json"))
            self.refuses(step, *more)
            self.assertEqual(read_text(os.path.join(self.w.record, "release.json")), held)

    def settled(self, _what):
        before = self.w.hub.writes()
        self.do("settle", says="was done; it is closed")
        self.assertEqual(self.w.hub.writes(), before)
        return False

    def given_up(self, what):
        self.refuses("settle", says="stays open")
        self.refuses("abandon", says="needs --decision")
        self.assertEqual(self.w.held("open")["what"], what)
        self.do("abandon", "--decision", "the owner: not there after an hour")
        held = self.w.held("abandoned")[-1]
        self.assertEqual((held["what"], held["decision"]), (what, "the owner: not there after an hour"))
        self.assertIn("OPEN: the write %r" % what, read_text(os.path.join(self.w.record, held["inventory"])))
        return True

    def test_before_it_is_saved(self):
        self.whole_way("before it is saved", lambda _what: True)
        self.assertEqual(self.w.hub.writes(), [w[1] for w in ALL])

    def test_before_it_is_sent(self):
        self.whole_way("before it is sent", self.given_up)
        self.assertEqual(self.w.hub.writes(), [w[1] for w in ALL])

    def test_the_request_does_not_arrive(self):
        self.whole_way("the request is held", self.given_up)
        self.assertEqual(self.w.hub.writes(), [w[1] for w in ALL for _twice in (1, 2)])

    def test_the_request_arrives_late(self):
        def after(what):
            self.refuses("settle", says="stays open")
            self.w.hub.arrive()
            return self.settled(what)
        self.whole_way("the request is held", after)
        self.assertEqual(self.w.hub.writes(), [w[1] for w in ALL])

    def test_the_answer_is_lost(self):
        self.whole_way("the answer is lost", self.settled)
        self.assertEqual(self.w.hub.writes(), [w[1] for w in ALL])

    def test_before_it_is_recorded(self):
        self.whole_way("before it is recorded", self.settled)
        self.assertEqual(self.w.hub.writes(), [w[1] for w in ALL])

    def test_after_it_is_recorded(self):
        self.whole_way("after it is recorded", lambda _what: False)
        self.assertEqual(self.w.hub.writes(), [w[1] for w in ALL])

    def test_what_was_given_up_and_comes_after_all_stops_the_next_step(self):
        for name, before, says in (("tag", "begin", "not from this record"), ("draft", "tag", "not from this record"), ("build", "draft", "was given up has come"), ("rerun", "failed", "was given up has come"),
                                   ("publish", "inspect", "other than the record says"), ("verify", "publish", "was given up has come")):
            with self.subTest(name):
                self.setUp()
                self.up_to(before)
                more = ("--latest",) if name == "publish" else ()
                what, request = WRITES[name][-1]
                self.interrupt(name, more, what, request, "the request is held")
                self.given_up(what)
                self.w.hub.arrive()
                self.refuses(name, *more, says=says)
                self.refuses("check", says=says)

    def test_a_given_up_tag_object_that_comes_late_changes_nothing(self):
        self.up_to("begin")
        self.interrupt("tag", (), "tag object", ("POST", "git/tags"), "the request is held")
        self.given_up("tag object")
        self.w.hub.arrive()
        self.do("check")
        self.do("tag")
        self.assertEqual((list(self.w.hub.refs), self.w.hub.refs[TAG]["sha"]), ([TAG], self.w.held("tag object")["sha"]))
        self.do("check")

    def test_a_given_up_run_that_comes_after_its_replacement(self):
        self.up_to("draft")
        self.interrupt("build", (), "run", DISPATCH, "the request is held")
        self.given_up("run")
        self.do("build")
        self.w.finish_build()
        self.do("wait")
        self.w.hub.arrive()
        self.refuses("keep", says="was given up has come")

    def test_a_run_that_has_filled_the_draft_before_it_is_known(self):
        self.up_to("draft")
        self.interrupt("build", (), "run", DISPATCH, "the answer is lost")
        self.w.finish_build()
        self.settled("run")
        for step, more in (("wait", ()), ("keep", ()), ("inspect", ()), ("publish", ("--latest",))):
            self.do(step, *more)
        self.assertEqual(self.w.hub.writes().count(DISPATCH), 1)

    def test_a_verification_stays_the_one_that_was_begun(self):
        self.up_to("publish")
        self.interrupt("verify", (), "run", DISPATCH, "the answer is lost")
        self.refuses("verify", "--waive-age", says="is open")
        self.settled("run")
        self.assertEqual(self.w.held("run")["inputs"]["waive_age"], "false")

    def test_what_was_done_is_not_given_up(self):
        self.up_to("tag")
        self.interrupt("draft", (), "draft", ("POST", "releases"), "the answer is lost")
        self.refuses("abandon", "--decision", "x", says="was done; use `settle`")
        self.settled("draft")


class Answers(Case):
    """What GitHub says to a write, and what of it closes the write."""

    def answered(self, status, body=b"{}"):
        self.w.hub.fault = {("POST", "releases$"): lambda h, _n: h.answer(status, body) or True}
        said = self.do("draft", code=1)
        self.w.hub.fault = {}
        return said

    def test_a_refusal_of_github_closes_it_and_a_failure_does_not(self):
        self.up_to("tag")
        for status in (400, 401, 403, 404, 409, 422, 429):
            with self.subTest(status):
                self.assertIn("Nothing was written", self.answered(status))
                self.assertIsNone(self.w.held("open"))
                self.assertEqual(self.w.held("history")[-1]["result"], "refused by GitHub with %d" % status)
        for status in (200, 202, 408, 500, 502, 503, 504):
            with self.subTest(status):
                self.assertIn("use `settle`", self.answered(status))
                self.assertEqual(self.w.held("open")["what"], "draft")
                self.do("abandon", "--decision", "a test")
        self.do("draft")

    def test_an_answer_that_cannot_be_read_or_is_about_something_else(self):
        self.up_to("tag")
        other = self.w.hub.release("v0.9.0", name="Nokori Meter v1.0.0", body="First.")
        for body in (b"no JSON", b"[1]", b'{"id": 999999}', b'{"id": "x"}', b'{"more": 1}', json.dumps(other).encode()):
            with self.subTest(body[:20]):
                self.answered(201, body)
                self.assertEqual((self.w.held("open")["what"], self.w.held("release")), ("draft", None))
                self.do("abandon", "--decision", "a test")

    def test_only_exactly_what_was_begun_is_taken_for_it(self):
        good = dict(name="Nokori Meter v1.0.0", body="First.", author={"login": "publisher"})
        for change in (dict(body="Second."), dict(name="Another"), dict(prerelease=True), dict(author={"login": "somebody"}), dict(draft=False)):
            with self.subTest(change):
                self.setUp()
                self.up_to("tag")
                self.w.hub.lose = ("request", "/releases$")
                self.do("draft", code=1)
                self.w.hub.release(TAG, **dict(good, **change))
                self.refuses("settle", says="stays open")
                self.w.hub.releases.clear()
                self.w.hub.release(TAG, **good)
                self.do("settle")

    def test_a_publication_with_other_notes_is_not_the_one_that_was_begun(self):
        self.up_to("inspect")
        self.w.hub.lose = ("answer", "/releases/101$")
        self.do("publish", "--latest", code=1)
        self.w.hub.releases[0]["body"] = "Other."
        self.refuses("settle", says="stays open")
        self.assertEqual((self.w.held("open")["what"], self.w.held("published")), ("publication", None))

    def test_a_look_that_fails_is_not_a_look_at_nothing(self):
        for step, before, lost, read in (("tag", "begin", "/git/tags$", r"/git/tags/\w+$"), ("draft", "tag", "/releases$", r"/releases\?per_page"), ("build", "draft", "/dispatches$", r"/runs\?event=\w+&created")):
            for answer in ((500, {}), (200, b"no JSON"), (403, {})):
                with self.subTest(step=step, answer=answer):
                    self.setUp()
                    self.up_to(before)
                    self.w.hub.lose = ("request", lost)
                    self.do(step, code=1)
                    # `status`, which abandon shows first, reads the releases as well: the failure is for the look after it.
                    seen = []
                    self.w.hub.fault = {("GET", read): lambda h, _n: (seen.append(1) or len(seen) > (1 if step == "draft" else 0)) and (h.answer(*answer) or True)}
                    self.refuses("abandon", "--decision", "a test")
                    self.assertTrue(seen)
                    self.assertIsNone(self.w.held("abandoned"))
                    self.assertTrue(self.w.held("open"))
                    self.w.hub.fault = {}
                    self.do("abandon", "--decision", "a test")

    def test_a_record_that_was_changed_settles_nothing(self):
        self.up_to("tag")
        self.w.hub.lose = ("answer", "/releases$")
        self.do("draft", code=1)
        notes = os.path.join(self.w.record, "notes.md")
        write_text(notes, "Other.\n")
        self.w.hub.releases[0]["body"] = "Other."
        for step, more in (("settle", ()), ("abandon", ("--decision", "a test"))):
            self.refuses(step, *more, says="notes.md in the record changed")
        self.assertEqual((self.w.held("open")["what"], self.w.held("release")), ("draft", None))

    def test_two_that_fit_are_none(self):
        self.up_to("tag")
        self.w.hub.lose = ("answer", "/releases$")
        self.do("draft", code=1)
        self.w.hub.releases.append(dict(self.w.hub.releases[0], id=999))
        self.refuses("settle", says="lists 2 releases")

    def test_two_runs_with_the_name_of_one_dispatch_are_none(self):
        self.up_to("draft")
        self.w.hub.lose = ("answer", "/dispatches$")
        self.do("build", code=1)
        self.w.runs.append(dict(self.w.runs[0], id=950))
        self.refuses("settle", says="lists 2 runs")

    def test_an_answer_that_names_another_tag_object(self):
        self.begin()
        self.w.hub.tag("v0.9.0", self.w.commit)
        other = self.w.hub.refs["v0.9.0"]["sha"]
        self.w.hub.fault = {("POST", "git/tags$"): lambda h, _n: h.answer(201, {"sha": other}) or True}
        self.do("tag", code=1, says="no tag object with this content")
        self.assertEqual((self.w.held("open")["what"], self.w.held("tag object")), ("tag object", None))

    def test_a_tag_object_is_found_by_its_content_with_either_end_of_its_message(self):
        for line_end in ("\n", ""):
            with self.subTest(line_end):
                self.setUp()
                self.begin()
                self.w.hub.line_end = line_end
                self.w.hub.lose = ("answer", "/git/tags$")
                self.do("tag", code=1, says="no answer")
                self.do("settle")
                self.do("tag")
                self.assertEqual(self.w.hub.writes(), [("POST", "git/tags"), ("POST", "git/refs")])

    def test_a_run_whose_number_is_not_in_the_answer(self):
        self.up_to("draft")
        real = self.w.hub.write
        self.w.hub.write = lambda h, method, path, given: real(h, method, path, {k: v for k, v in given.items() if k != "return_run_details"})
        self.do("build")
        self.assertEqual(self.w.held("run")["id"], 900)

    def test_what_shows_only_after_some_seconds(self):
        self.up_to("tag")
        shown = []
        self.w.hub.fault = {("GET", r"/releases/\d+$"): lambda h, _n: len(shown) < 3 and (shown.append(1) or h.answer(404) or True)}
        self.do("draft")
        self.assertEqual((self.w.waits, self.w.hub.writes().count(("POST", "releases"))), (3, 1))


if __name__ == "__main__":
    unittest.main()
