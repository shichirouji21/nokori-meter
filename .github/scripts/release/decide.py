"""Decides what a run of the release workflow is for, before anything else runs, and refuses everything else.

  python3 decide.py             reads the variables of the workflow's step (see `read`), prints NAME=VALUE lines

Modes:
  build             archives of the pull request's head, of the commit the run was started on, or of a tag
  build-and-attach  archives of a tag for its empty draft; from the default branch only, with both commits named
  verify-published  a public release from outside; from the release's own tag only, with the kept checksum as well, and
                    with the commit whose scripts the release record names

A verification starts on the tag, so this file, what it imports and the workflow file are those of the tagged commit and
cannot be corrected for that release (TAGGED in publish.py). It is kept small for that reason. All other scripts of a run
are checked out by the commit that this file prints."""

import os
import re
import sys

import documented
import github
from common import Refused, require

MODES = ("build", "build-and-attach", "verify-published")
COMMIT = re.compile(r"[0-9a-f]{40}")


def decide(given, commit_of_tag):
    """What this run does. `commit_of_tag` asks GitHub for the commit of an annotated tag."""
    event, head = given["event"], given["sha"]
    if event == "pull_request":
        require(not any(given[k] for k in ("action", "tag", "source", "tooling", "manifest", "release_id", "request", "waive_age")), "a pull request brings no inputs")
        require(COMMIT.fullmatch(given["pr_sha"]) and given["pr_repo"], "the pull request has no head")
        return {"mode": "build", "state": "candidate", "source_sha": given["pr_sha"], "source_repo": given["pr_repo"], "tooling_sha": given["pr_sha"], "tooling_repo": given["pr_repo"], "waive_age": ""}
    require(event == "workflow_dispatch", "no run for the event %s" % event)
    mode, tag = given["action"], given["tag"]
    require(mode in MODES, "no such action: %r" % mode)
    require(COMMIT.fullmatch(head), "the run has no commit")
    for name in ("source", "tooling"):
        require(not given[name] or COMMIT.fullmatch(given[name]), "expected_%s_sha is no full commit" % name)
    require(mode == "verify-published" or not given["tooling"] or given["tooling"] == head, "this run has the scripts of %s, not of %s" % (head, given["tooling"]))
    require(not given["waive_age"] or mode == "verify-published", "waive_age is for verify-published")
    require(not given["manifest"] or mode == "verify-published", "expected_manifest_sha256 is for verify-published")
    if mode != "build":
        require(tag and given["source"] and given["tooling"], "%s needs release_tag, expected_source_sha and expected_tooling_sha" % mode)
        place = "refs/tags/" + tag if mode == "verify-published" else "refs/heads/" + given["default_branch"]
        require(given["ref"] == place, "%s runs from %s only, not from %s" % (mode, place, given["ref"]))
    require(not given["release_id"] or mode == "build-and-attach", "expected_release_id is for build-and-attach")
    require(mode != "build-and-attach" or re.fullmatch(r"[1-9]\d*", given["release_id"]), "build-and-attach needs expected_release_id, the number of the empty draft")
    if mode == "verify-published":
        require(re.fullmatch(r"[0-9a-f]{64}", given["manifest"]), "verify-published needs expected_manifest_sha256, kept from before the publication")
        require(not given["waive_age"] or given["repository"] != documented.REPOSITORY, "the age limit is not waived for %s" % documented.REPOSITORY)
    if mode != "build" or given["request"]:
        inputs = dict(zip(github.INPUTS, (mode, tag, given["source"], given["tooling"], given["release_id"], given["manifest"], "true" if given["waive_age"] else "false")))
        require(given["request"] == github.request_of(given["request"][:8], inputs), "the request %r was not made for these inputs" % given["request"])
    source = head
    if tag:
        require(re.fullmatch(r"v\d+\.\d+\.\d+", tag), "not a release tag: %r" % tag)
        source = commit_of_tag(tag)
    require(COMMIT.fullmatch(source), "the source is no commit")
    require(not given["source"] or given["source"] == source, "the source is %s, not %s" % (source, given["source"]))
    require(mode != "verify-published" or head == source, "the run started on %s, and the tag names %s" % (head, source))
    return {"mode": mode, "state": "tagged" if tag else "candidate", "source_sha": source, "source_repo": given["repository"],
            "tooling_sha": given["tooling"] if mode == "verify-published" else head, "tooling_repo": given["repository"],
            "waive_age": "yes" if given["waive_age"] else ""}


def read(env):
    names = {"event": "GITHUB_EVENT_NAME", "repository": "GITHUB_REPOSITORY", "ref": "GITHUB_REF", "sha": "GITHUB_SHA", "default_branch": "DEFAULT_BRANCH", "pr_sha": "PR_HEAD_SHA",
             "pr_repo": "PR_HEAD_REPO", "action": "INPUT_ACTION", "tag": "INPUT_TAG", "source": "INPUT_SOURCE_SHA", "tooling": "INPUT_TOOLING_SHA", "manifest": "INPUT_MANIFEST", "release_id": "INPUT_RELEASE_ID", "request": "INPUT_REQUEST", "waive_age": "INPUT_WAIVE_AGE"}
    given = {k: env.get(v, "") for k, v in names.items()}
    require(given["waive_age"] in ("", "false", "true"), "waive_age is %r" % given["waive_age"])
    given["waive_age"] = given["waive_age"] == "true"
    return given


def main():
    try:
        require(len(sys.argv) == 1, "no arguments are taken")
        given = read(os.environ)
        hub = github.GitHub(given["repository"], os.environ.get("GH_TOKEN"))
        for item in decide(given, hub.commit).items():
            print("%s=%s" % item)
    except Refused as e:
        sys.exit("decide: %s" % e)


if __name__ == "__main__":
    main()
