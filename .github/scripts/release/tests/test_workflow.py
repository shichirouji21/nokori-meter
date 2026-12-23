import os
import re
import unittest

import pins
import runtime
from common import TARGETS, read_text

HERE = os.path.dirname(os.path.abspath(__file__))
WORKFLOW = os.path.join(HERE, "../../../workflows/release-binaries.yml")


@unittest.skipUnless(os.path.exists(WORKFLOW), "the scripts are here without the workflow")
class Workflow(unittest.TestCase):
    def setUp(self):
        self.text = read_text(WORKFLOW)
        body = self.text.split("\njobs:\n", 1)[1]
        parts = re.split(r"^  ([a-z]+):\n", body, flags=re.M)
        self.jobs = dict(zip(parts[1::2], parts[2::2]))

    def test_has_the_jobs_and_nothing_else(self):
        self.assertEqual(sorted(self.jobs), ["attach", "build", "collect", "draft", "preflight", "public", "verify"])

    def test_every_action_is_pinned_to_a_commit(self):
        used = re.findall(r"uses: (\S+)", self.text)
        self.assertGreater(len(used), 10)
        for action in used:
            self.assertRegex(action, r"^actions/(checkout|upload-artifact|download-artifact)@[0-9a-f]{40}$")
        self.assertEqual(len({a for a in used}), 3)

    def test_no_checkout_keeps_its_credentials(self):
        self.assertEqual(self.text.count("uses: actions/checkout@"), self.text.count("persist-credentials: false"))

    def test_shell_gets_values_by_variables_only(self):
        for step in re.findall(r"^( +)run: (\|\n(?:\1  .*\n|\n)+|.*\n)", self.text, re.M):
            self.assertNotIn("${{", step[1])

    def test_two_jobs_can_write_and_they_run_no_product(self):
        self.assertEqual(self.text.count("contents: write"), 2)
        self.assertIn("\npermissions:\n  contents: read\n", self.text)
        for name in ("draft", "attach"):
            self.assertIn("contents: write", self.jobs[name])
            self.assertNotIn("path: source", self.jobs[name])
            self.assertEqual(re.findall(r"\$SCRIPTS/(\w+)\.py", self.jobs[name]), ["github"])
            self.assertIn("mode == 'build-and-attach'", self.jobs[name])

    def test_no_secret_no_cache_no_privileged_event(self):
        for word in ("secrets.", "pull_request_target", "actions/cache", "id-token", "workflow_run"):
            self.assertNotIn(word, self.text)

    def test_jobs_that_run_archives_have_no_token(self):
        for name in ("build", "collect", "verify"):
            self.assertNotIn("github.token", self.jobs[name])

    def test_verification_does_not_build_and_building_does_not_verify(self):
        self.assertEqual(re.findall(r"\$SCRIPTS/(\w+)\.py", self.jobs["verify"]), ["published"])
        self.assertIn("mode == 'verify-published'", self.jobs["verify"])
        self.assertNotIn("verify-published", self.jobs["build"])

    def test_all_four_targets_in_both_matrices(self):
        for name in ("build", "verify"):
            self.assertEqual(sorted(re.findall(r"- \{ target: (\S+), runner: \S+ \}", self.jobs[name])), sorted(TARGETS))

    def test_a_later_job_does_not_run_after_a_failure(self):
        for name, needed in {"collect": ["build"], "attach": ["draft", "collect"]}.items():
            condition = re.search(r"^    if: (.*)$", self.jobs[name], re.M).group(1)
            for job in needed:
                self.assertIn("needs.%s.result == 'success'" % job, condition)

    def test_artifacts_belong_to_an_attempt(self):
        for name in re.findall(r"^          (?:name|pattern): (.*)$", self.text, re.M):
            self.assertTrue(name.endswith("-${{ github.run_attempt }}"), name)

    def test_images_and_pins_are_by_digest(self):
        for image in list(runtime.IMAGES.values()) + [pins.ALPINE_IMAGE]:
            self.assertRegex(image, r"@sha256:[0-9a-f]{64}$")


if __name__ == "__main__":
    unittest.main()
