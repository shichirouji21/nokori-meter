import os
import re
import unittest

import github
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

    def runs(self, job, **facts):
        """Whether GitHub starts a job, by its own condition. Everything that an earlier job says is a lie in favour of it."""
        condition = re.search(r"^    if: (.*)$", self.jobs[job], re.M).group(1)
        condition = re.sub(r"^\$\{\{(.*)\}\}$", r"\1", condition.strip()).strip()
        given = dict({"github.event_name": "workflow_dispatch", "inputs.action": "build-and-attach", "github.ref": "refs/heads/main", "github.event.repository.default_branch": "main"}, **facts)
        names = set(re.findall(r"\b(?:github|inputs|needs)(?:\.\w+)+", condition))
        unknown = {n for n in names if n not in given and not re.fullmatch(r"needs\.\w+\.(result|outputs\.mode)", n)}
        self.assertEqual(unknown, set(), "the condition goes by something that this test does not know")
        value = lambda n: given.get(n, "success" if n.endswith(".result") else facts.get("mode", "build-and-attach"))
        python = re.sub(r"\b(?:github|inputs|needs)(?:\.\w+)+", lambda m: repr(value(m.group(0))), condition).replace("&&", " and ").replace("||", " or ")
        python = re.sub(r"!(?!=)", " not ", python).replace("cancelled()", "False")
        return eval(python, {"__builtins__": {}, "format": lambda text, *a: text.replace("{0}", a[0])})

    def test_no_lie_of_an_earlier_job_starts_a_job_that_can_write(self):
        others = {"a pull request": {"github.event_name": "pull_request", "inputs.action": "", "github.ref": "refs/pull/2/merge"}, "a pull request that claims the action": {"github.event_name": "pull_request"},
                  "a push": {"github.event_name": "push"}, "another branch": {"github.ref": "refs/heads/other"}, "a branch with a like name": {"github.ref": "refs/heads/main2"}, "a tag": {"github.ref": "refs/tags/main"},
                  "a build": {"inputs.action": "build"}, "a verification": {"inputs.action": "verify-published"}, "no action": {"inputs.action": ""}, "an earlier job that says no": {"mode": "build"}}
        for job in ("draft", "attach"):
            self.assertIs(self.runs(job), True)
            for name, facts in others.items():
                with self.subTest(job=job, facts=name):
                    self.assertIs(self.runs(job, **facts), False)
            for needed in re.findall(r"needs\.(\w+)\.result", re.search(r"^    if: (.*)$", self.jobs[job], re.M).group(1)):
                for result in ("failure", "skipped", "cancelled", ""):
                    with self.subTest(job=job, needed=needed, result=result):
                        self.assertIs(self.runs(job, **{"needs.%s.result" % needed: result}), False)

    def test_a_job_that_can_write_takes_nothing_but_the_checksum_from_an_earlier_one(self):
        for name in ("draft", "attach"):
            steps = self.jobs[name].split("    steps:\n", 1)[1]
            self.assertEqual(set(re.findall(r"needs\.[\w.]+", steps)), {"needs.collect.outputs.manifest"} if name == "attach" else set())
            self.assertIn("ref: ${{ github.sha }}", steps)
            self.assertIn('test "$(git -C tooling rev-parse HEAD)" = "$GITHUB_SHA" && test "$GITHUB_SHA" = "$TOOLING_SHA"', steps)

    def test_every_job_looks_at_what_it_checked_out(self):
        for name, body in self.jobs.items():
            for path in set(re.findall(r"^          path: (tooling|source)$", body, re.M)):
                with self.subTest(job=name, path=path):
                    self.assertRegex(body, r'test "\$\(git -C %s rev-parse HEAD\)" = "' % path)

    def test_the_publishers_script_is_not_run_here(self):
        self.assertNotIn("$SCRIPTS/publish.py", self.text)

    def test_every_input_is_behind_the_name_of_a_run(self):
        inputs = set(re.findall(r"^      (\w+):$", self.text.split("    inputs:\n", 1)[1].split("\npermissions:", 1)[0], re.M))
        self.assertEqual(inputs, set(github.INPUTS) | {"request"})
        name = re.search(r"^run-name: (.*)$", self.text, re.M).group(1)
        self.assertIn("inputs.request", name)
        given = set(re.findall(r"^          INPUT_\w+: \$\{\{ inputs\.(\w+) \}\}$", self.jobs["preflight"], re.M))
        self.assertEqual(given, inputs, "preflight does not see every input")

    def test_the_name_of_a_run_is_the_one_that_is_looked_for(self):
        name = re.search(r"^run-name: (.*)$", self.text, re.M).group(1)
        form, order = re.search(r"\|\| format\('([^']+)', ([^)]+)\)", name).groups()
        order = [n.strip().replace("inputs.", "") for n in order.split(",")]
        given = {n: "<%s>" % n for n in order}
        self.assertEqual(re.sub(r"\{(\d)\}", lambda m: given[order[int(m.group(1))]], form), github.title_of(given))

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
