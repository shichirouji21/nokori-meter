import datetime
import unittest

import collect
import documented
import github
import package
import pins
import published
from common import TARGETS, Refused, sha256_bytes
from fake_github import FakeGitHub

COMMIT, TAG, REPO = "a" * 40, "v1.0.1", "o/r"
PUBLISHED = "2026-12-23T10:00:00Z"
HELD = ("mise by @jdx \u2013 installing 1 tool\nmise ERROR Failed to install github:o/r@latest: no versions found for github:o/r matching minimum_release_age (24h): it hid 1 release, "
        "the newest being 1.0.1 (released 2026-12-23, eligible 2026-12-24 10:00 UTC). Install that one now with `github:o/r@1.0.1`, or lower ...")


def at(text):
    return datetime.datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=datetime.timezone.utc)


DAY = datetime.timedelta(hours=24)


class Unpinned(unittest.TestCase):
    """The state of the command without a version, from what was observed: versions, times and the limit."""

    def state(self, now="2026-12-23 12:00", version="1.0.1", published_at=PUBLISHED, limit=DAY, **seen):
        return published.unpinned_state(version, published_at, limit, at(now), **seen)

    def test_the_table(self):
        before, after = "2026-12-24 09:59", "2026-12-24 10:00"
        ends = at("2026-12-24 10:00")
        for now, seen, state, until in (
                (before, dict(chosen="1.0.1"), "passed", None), (after, dict(chosen="1.0.1"), "passed", None),
                (before, dict(chosen="1.0.0"), "pending", ends), (after, dict(chosen="1.0.0"), "failed", None), (before, dict(chosen="0.9.12"), "pending", ends),
                (before, dict(chosen="1.0.2"), published.SUPERSEDED, None), (after, dict(chosen="1.1.0"), published.SUPERSEDED, None), (after, dict(chosen="1.0.10"), published.SUPERSEDED, None),
                (before, dict(hidden="1.0.1", named=DAY), "pending", ends), (after, dict(hidden="1.0.1", named=DAY), "failed", None),
                # A newer release is held back as well, while this one's own limit still runs.
                (before, dict(hidden="1.1.0", named=DAY), "pending", ends), (after, dict(hidden="1.1.0", named=DAY), "failed", None),
                (before, dict(hidden="1.0.0", named=DAY), "failed", None), (before, dict(hidden="1.0.1", named=2 * DAY), "failed", None), (before, dict(hidden="1.0.1"), "failed", None)):
            with self.subTest(now=now, **{k: str(v) for k, v in seen.items()}):
                if state == "failed":
                    with self.assertRaises(Refused):
                        self.state(now, **seen)
                else:
                    said, reason, when = self.state(now, **seen)
                    self.assertEqual((said, when), (state, until))
                    self.assertTrue(reason)

    def test_the_limit_is_the_one_that_was_read(self):
        week = datetime.timedelta(days=7)
        self.assertEqual(self.state("2026-12-29 00:00", limit=week, chosen="1.0.0")[2], at("2026-12-30 10:00"))
        self.assertEqual(self.state("2026-12-29 00:00", limit=week, hidden="1.0.1", named=week)[0], "pending")

    def test_what_cannot_be_ordered_or_was_not_observed_is_refused(self):
        for seen in (dict(), dict(chosen="1.0.1", hidden="1.0.1", named=DAY), dict(chosen=""), dict(chosen="1.0.1-rc1"), dict(chosen="v1.0.1"), dict(chosen="1.0"), dict(chosen="01.0.1"), dict(chosen="1.0.1\n"), dict(chosen=1), dict(chosen="9" * 40 + ".0.0"), dict(hidden="latest", named=DAY)):
            with self.subTest(seen), self.assertRaises(Refused):
                self.state(**seen)

    def test_a_release_without_a_usable_time_is_refused(self):
        for when in (None, "", 0, "2026-12-23", "2026-13-01T00:00:00Z", "2026-12-23T10:00:00+01:00", "NaN", "2026-12-23T10:00:00Z\n", "2027-12-23T10:00:00Z"):
            for seen in (dict(chosen="1.0.1"), dict(chosen="1.0.2"), dict(hidden="1.0.1", named=DAY)):
                with self.subTest(when=when, seen=str(seen)), self.assertRaises(Refused):
                    self.state(published_at=when, **seen)


class Client(unittest.TestCase):
    """What is read from mise's own words."""

    def test_a_refusal_for_an_age(self):
        self.assertEqual(published.refusal(HELD, REPO), ("1.0.1", DAY))
        self.assertEqual(published.refusal(HELD.replace("24h", "72h").replace("being 1.0.1", "being 1.1.0"), REPO), ("1.1.0", 3 * DAY))

    def test_no_other_failure_is_one(self):
        for output in ("", "mise ERROR HTTP status client error (403 rate limit exceeded)", "mise ERROR cannot verify nokori-meter-v1.0.1-macos-arm64.tar.gz", "no versions found for github:o/r",
                       HELD.replace("github:o/r matching", "github:o/other matching")):
            with self.subTest(output), self.assertRaises(Refused):
                published.refusal(output, REPO)

    def test_a_length_of_time(self):
        for text, hours in (("24h", 24), ("1d", 24), ("7d", 168), ("2w", 336), ("90m", 1.5), ("0s", 0)):
            self.assertEqual(published.span(text), datetime.timedelta(hours=hours))
        for text in (None, "", "24", "h", "-1h", "1.5h", "6mo", "1y", "2024-06-01", "24h ", "NaN", "9999999h"):
            with self.subTest(text), self.assertRaises(Refused):
                published.span(text)
        self.assertEqual(published.span(pins.MISE_AGE_LIMIT), DAY)


class Verdict(unittest.TestCase):
    def of(self, hand="passed", pinned="passed", unpinned="passed"):
        return published.verdict({"by hand": {"state": hand}, "mise, fixed version": {"state": pinned}, "mise, no version": {"state": unpinned}})

    def test_only_three_passes_are_a_pass(self):
        self.assertEqual(self.of(), "passed")
        self.assertEqual(self.of(unpinned="pending"), "incomplete")
        self.assertEqual(self.of(unpinned="passed, not as written"), "incomplete")
        self.assertEqual(self.of(unpinned=published.SUPERSEDED), "superseded")

    def test_nothing_else_can_be_pending_superseded_or_missing(self):
        for states in (dict(hand="pending"), dict(pinned="pending"), dict(pinned="passed, not as written"), dict(pinned=published.SUPERSEDED), dict(hand=published.SUPERSEDED), dict(unpinned="failed"), dict(unpinned="")):
            with self.subTest(states), self.assertRaises(Refused):
                self.of(**states)
        with self.assertRaises(Refused):
            published.verdict({"by hand": {"state": "passed"}, "mise, fixed version": {"state": "passed"}})

    def test_three_platforms_with_mixed_states(self):
        for states, said in (("passed passed passed", "passed"), ("passed incomplete passed", "incomplete"), ("passed superseded passed", "superseded"), ("superseded superseded superseded", "superseded"), ("incomplete superseded passed", "incomplete"),
                             ("superseded incomplete incomplete", "incomplete"), ("failed passed passed", "failed"), ("superseded failed incomplete", "failed"), ("passed superseded failed", "failed"), ("incomplete incomplete incomplete", "incomplete")):
            with self.subTest(states):
                self.assertEqual(published.combined(states.split()), said)
                self.assertEqual(published.combined(states.split()[::-1]), said)
        for states in ([], ["passed", "fine"], ["passed", ""], ["passed", None]):
            with self.subTest(states), self.assertRaises(Refused):
                published.combined(states)


class Look(unittest.TestCase):
    def setUp(self):
        self.hub = FakeGitHub(REPO)
        self.addCleanup(self.hub.close)
        self.api = github.GitHub(REPO, None, self.hub.url, self.hub.url)
        self.hub.tag(TAG, COMMIT)
        self.release = self.hub.release(TAG, draft=False)
        self.files = {package.asset_name(TAG, t): t.encode() for t in TARGETS}
        self.files["SHA256SUMS"] = collect.manifest({n: sha256_bytes(d) for n, d in self.files.items()}).encode()
        for name, data in self.files.items():
            self.hub.asset(self.release, name, data)
        self.kept = sha256_bytes(self.files["SHA256SUMS"])

    def look(self, manifest=None):
        return published.look(self.api, TAG, COMMIT, manifest or self.kept)

    def test_a_good_release(self):
        found = self.look()
        self.assertEqual((found["tag"], found["digests"]["SHA256SUMS"]), (TAG, self.kept))
        self.assertEqual([p for _m, p, _t in self.hub.log if "latest" in p], [])
        self.assertEqual([m for m, _p, _t in self.hub.log if m != "GET"], [])

    def test_files_that_agree_with_each_other_do_not_pass_for_the_kept_ones(self):
        with self.assertRaises(Refused) as e:
            self.look("0" * 64)
        self.assertIn("not the kept one", str(e.exception))

    def test_the_first_release_has_scripts_of_its_own(self):
        self.hub.tag("v1.0.0", COMMIT)
        old = self.hub.release("v1.0.0", draft=False)
        for target in TARGETS + ("macos-x64",):
            self.hub.asset(old, package.asset_name("v1.0.0", target), b"x")
        with self.assertRaises(Refused) as e:
            published.look(self.api, "v1.0.0", COMMIT, self.kept)
        self.assertIn("v1.0.0 was made and is verified by its own scripts; these are for v1.0.1 and later, which have no archive for Intel Macs", str(e.exception))

    def test_refusals(self):
        def draft(): self.release["draft"] = True
        def prerelease(): self.release["prerelease"] = True
        def fewer(): self.release["assets"].pop()
        def more(): self.hub.asset(self.release, "more", b"x")
        def no_digest(): self.release["assets"][0]["digest"] = None
        def half(): self.release["assets"][0]["state"] = "starter"
        def moved(): self.hub.tag(TAG, "b" * 40)
        def no_time(): self.release["published_at"] = None
        for change in (draft, prerelease, fewer, more, no_digest, half, moved, no_time):
            with self.subTest(change.__name__):
                self.setUp()
                change()
                with self.assertRaises(Refused):
                    self.look()


class Documented(unittest.TestCase):
    TEXT = "# T\n\n### Install\n\nwords\n\n```bash\na shichirouji21/nokori-meter\n# no heading\n```\n\n```nix\nx\n```\n\n```bash\nb\n```\n\n#### Below\n\n```bash\nc\n```\n\n### Next\n\n```bash\nd\n```\n"

    def test_takes_the_blocks_of_the_section(self):
        self.assertEqual(documented.commands(self.TEXT, "### Install"), ["a shichirouji21/nokori-meter\n# no heading\n", "b\n", "c\n"])

    def test_refuses_a_section_that_is_missing_empty_or_there_twice(self):
        for text, heading in ((self.TEXT, "### Gone"), (self.TEXT, "## Install"), (self.TEXT + "### Install\n", "### Install"), ("### Install\n\nwords\n", "### Install"),
                              ("### Install\n\n```bash\n\n```\n", "### Install"), ("### Install\n\n```sh\nx\n```\n", "### Install"), ("### Install\n## Up\n```bash\nx\n```\n", "### Install")):
            with self.subTest(text[:30]), self.assertRaises(Refused):
                documented.commands(text, heading)

    def test_puts_a_rehearsal_repository_in_the_place_of_the_real_one(self):
        self.assertEqual(documented.for_repository("get shichirouji21/nokori-meter/x", "o/r"), "get o/r/x")
        with self.assertRaises(Refused):
            documented.for_repository("get somebody/else", "o/r")


if __name__ == "__main__":
    unittest.main()
