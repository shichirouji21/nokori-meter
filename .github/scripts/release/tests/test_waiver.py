"""Whether mise's age limit was lifted, from the command that ran to the verdict: published.py writes it, publish.py reads it."""

import argparse
import datetime
import json
import os
import unittest
from unittest import mock

import published
import test_install
from common import Refused, read_text, write_text
from publisher import Case
from test_published import HELD

NONE = "none of the client's settings changed"
LIFTED = {"MISE_MINIMUM_RELEASE_AGE": "0s"}


class Producer:
    """published.install with its own judgement of the command without a version. A stand-in is the client, and what comes before is taken as passed."""

    def __init__(self, test):
        self.p = test_install.Mise("go")
        self.p.setUp()
        test.addCleanup(self.p.doCleanups)
        self.says, self.settings = self.p.says, []

    def run(self, *answers, waive=False):
        """public.json, and the refusal if there was one. `answers`: (status, output) of each time that the client is asked."""
        p, given, self.settings = self.p, iter(answers), []
        evidence = os.path.join(p.dir, "evidence")
        os.makedirs(evidence, exist_ok=True)
        write_text(evidence + "/state.json", json.dumps({"tag": test_install.TAG, "commit": "a" * 40, "digests": {"SHA256SUMS": p.kept}, "published_at": p.lately()}))
        a = argparse.Namespace(repo=test_install.REPO, tag=test_install.TAG, commit="a" * 40, manifest=p.kept, tools=p.tools, source=p.dir, tooling_sha="b" * 40, state_of_release=evidence + "/state.json", waive_age=waive)

        def by_hand(install):
            install.trusted = published.contents(os.path.join(p.dir, "tree"))
            return {"state": "passed"}

        def asked(_install, _name, _command, env):
            self.settings.append(dict(env))
            return (p.home, datetime.datetime.now(datetime.timezone.utc)) + next(given)
        refused = None
        with mock.patch.multiple(published.Install, by_hand=by_hand, pinned=lambda _i: {"state": "passed"}, one_command=lambda _i, _where: "mise use -g github:o/r", mise=asked), \
                mock.patch.object(published, "fetch", lambda *_a: None), mock.patch.object(published.package, "check_source", lambda *_a: None), mock.patch.object(published.runtime, "fetch_images", lambda *_a: None), \
                mock.patch.dict(os.environ, {k: "" for k in os.environ if "TOKEN" in k or "SECRET" in k or "PASSWORD" in k}):
            try:
                published.install(a, evidence)
            except Refused as e:
                refused = str(e)
        return json.loads(read_text(evidence + "/public.json")), refused


class Waiver(Case):
    def setUp(self):
        super().setUp()
        self.producer = Producer(self)

    def verdict_of(self, made, waive, code, says):
        """The same words in the results of a run that was started with or without the waiver."""
        self.do("verify", *(["--waive-age"] if waive else []))
        self.w.finish_verify(change=lambda _target, found: found.update({k: made[k] for k in ("settings", "routes", "verdict")}))
        self.do("wait")
        return self.do("verdict", code=code, says=says)

    def test_the_setting_is_named_when_it_was_used_and_only_then(self):
        self.up_to("publish")
        worked, held = (0, ""), (1, HELD)
        for waive, answers, used, state, code, says in ((False, [worked], [{}], "passed", 0, "VERDICT: PASSED"), (True, [worked], [{}], "passed", 0, "VERDICT: PASSED"), (False, [held], [{}], "pending", 3, "VERDICT: INCOMPLETE"),
                                                        (True, [held, worked], [{}, LIFTED], "passed, not as written", 3, "VERDICT: INCOMPLETE")):
            with self.subTest(waive=waive, state=state):
                made, refused = self.producer.run(*answers, waive=waive)
                self.assertIsNone(refused)
                self.assertEqual((self.producer.settings, made["routes"]["mise, no version"]["state"]), (used, state))
                self.assertEqual(made["settings"], published.WAIVED + " for one command: " + state if LIFTED in used else NONE)
                self.verdict_of(made, waive, code, says)

    def test_a_failure_says_whether_the_setting_was_used(self):
        self.producer.says(version="0.9.0", tool="github:o/another")
        for answers, used in (([(0, "")], False), ([(1, HELD), (0, "")], True), ([(1, HELD), (1, "mise ERROR no space")], True), ([(1, "mise ERROR no space")], False)):
            with self.subTest(answers=len(answers), used=used):
                made, refused = self.producer.run(*answers, waive=True)
                self.assertTrue(refused)
                self.assertEqual((made["verdict"], made["failure"]), ("failed", refused))
                self.assertEqual(made["settings"], published.WAIVED + " for one command: failed" if used else NONE)

    def test_a_result_that_contradicts_itself_or_its_run_gives_no_verdict(self):
        self.up_to("publish")
        lifted, _ = self.producer.run((1, HELD), (0, ""), waive=True)
        plain, _ = self.producer.run((0, ""))
        for name, waive, made in (("lifted in a run that did not allow it", False, lifted), ("lifted, and passed as written", True, dict(plain, settings=lifted["settings"])), ("not as written, and nothing lifted", True, dict(lifted, settings=NONE)),
                                  ("lifted, and called passed", True, dict(lifted, verdict="passed"))):
            with self.subTest(name):
                self.verdict_of(made, waive, 1, "contradicts itself or its run")
                self.assertIsNone(self.w.held("verifications"))


if __name__ == "__main__":
    unittest.main()
