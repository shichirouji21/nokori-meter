"""Decides what a run of the release workflow is for, before anything is built, and refuses everything else.

  python3 preflight.py decide   reads the variables of the workflow's step (see `read`), prints NAME=VALUE lines
  python3 preflight.py source CHECKOUT vX.Y.Z|""
                                checks the source to be released and prints release_tag=vX.Y.Z

Modes:
  build             archives of the pull request's head, of the commit the run was started on, or of a tag
  build-and-attach  archives of a tag for its empty draft; from the default branch only, with both commits named
  verify-published  a public release from outside; from the default branch only, with the kept checksum as well"""

import os
import re
import sys

import documented
import github
import inventory
import lock
import package
from common import PRODUCT, Refused, read_text, require

MODES = ("build", "build-and-attach", "verify-published")
COMMIT = re.compile(r"[0-9a-f]{40}")


def decide(given, commit_of_tag):
    """What this run does. `commit_of_tag` asks GitHub for the commit of an annotated tag."""
    event, head = given["event"], given["sha"]
    if event == "pull_request":
        require(not any(given[k] for k in ("action", "tag", "source", "tooling", "manifest", "waive_age")), "a pull request brings no inputs")
        require(COMMIT.fullmatch(given["pr_sha"]) and given["pr_repo"], "the pull request has no head")
        return {"mode": "build", "state": "candidate", "source_sha": given["pr_sha"], "source_repo": given["pr_repo"], "tooling_sha": given["pr_sha"], "tooling_repo": given["pr_repo"], "waive_age": ""}
    require(event == "workflow_dispatch", "no run for the event %s" % event)
    mode, tag = given["action"], given["tag"]
    require(mode in MODES, "no such action: %r" % mode)
    require(COMMIT.fullmatch(head), "the run has no commit")
    for name in ("source", "tooling"):
        require(not given[name] or COMMIT.fullmatch(given[name]), "expected_%s_sha is no full commit" % name)
    require(not given["tooling"] or given["tooling"] == head, "this run has the scripts of %s, not of %s" % (head, given["tooling"]))
    require(not given["waive_age"] or mode == "verify-published", "waive_age is for verify-published")
    require(not given["manifest"] or mode == "verify-published", "expected_manifest_sha256 is for verify-published")
    if mode != "build":
        require(given["ref"] == "refs/heads/" + given["default_branch"], "%s runs from %s only, not from %s" % (mode, given["default_branch"], given["ref"]))
        require(tag and given["source"] and given["tooling"], "%s needs release_tag, expected_source_sha and expected_tooling_sha" % mode)
    if mode == "verify-published":
        require(re.fullmatch(r"[0-9a-f]{64}", given["manifest"]), "verify-published needs expected_manifest_sha256, kept from before the publication")
        require(not given["waive_age"] or given["repository"] != documented.REPOSITORY, "the age limit is not waived for %s" % documented.REPOSITORY)
    source = head
    if tag:
        require(re.fullmatch(r"v\d+\.\d+\.\d+", tag), "not a release tag: %r" % tag)
        source = commit_of_tag(tag)
    require(COMMIT.fullmatch(source), "the source is no commit")
    require(not given["source"] or given["source"] == source, "the source is %s, not %s" % (source, given["source"]))
    return {"mode": mode, "state": "tagged" if tag else "candidate", "source_sha": source, "source_repo": given["repository"], "tooling_sha": head, "tooling_repo": given["repository"],
            "waive_age": "yes" if given["waive_age"] else ""}


def read(env):
    names = {"event": "GITHUB_EVENT_NAME", "repository": "GITHUB_REPOSITORY", "ref": "GITHUB_REF", "sha": "GITHUB_SHA", "default_branch": "DEFAULT_BRANCH", "pr_sha": "PR_HEAD_SHA",
             "pr_repo": "PR_HEAD_REPO", "action": "INPUT_ACTION", "tag": "INPUT_TAG", "source": "INPUT_SOURCE_SHA", "tooling": "INPUT_TOOLING_SHA", "manifest": "INPUT_MANIFEST", "waive_age": "INPUT_WAIVE_AGE"}
    given = {k: env.get(v, "") for k, v in names.items()}
    require(given["waive_age"] in ("", "false", "true"), "waive_age is %r" % given["waive_age"])
    given["waive_age"] = given["waive_age"] == "true"
    return given


# ------------------------------------------------------------------ the source

def changelog_section(text, version):
    """The notes of a version: what stands under its heading, which is there once."""
    lines = text.splitlines()
    heading = "## " + version
    require(lines.count(heading) == 1, "CHANGELOG.md has %d headings %r" % (lines.count(heading), heading))
    section = []
    for line in lines[lines.index(heading) + 1:]:
        if re.match(r"## ", line):
            break
        section.append(line)
    notes = "\n".join(section).strip()
    require(notes, "CHANGELOG.md says nothing under %r" % heading)
    return notes + "\n"


def check_versions(checkout, version):
    """Every place that names the version of this release names this one."""
    file = lambda name: read_text(os.path.join(checkout, name))
    changelog = file("CHANGELOG.md")
    changelog_section(changelog, version)
    first = [l for l in changelog.splitlines() if l.startswith("## ")][:2]
    require(first == ["## Unreleased", "## " + version], "CHANGELOG.md begins with %s" % " and ".join(first))
    shown = re.escape(version)
    readme, guide = file("README.md"), file("docs/installation.md")
    badge = re.findall(r"img\.shields\.io/badge/version-([^)\s]*?)-\w+\)", readme)
    require(badge == [version], "the version badge of the README says %s" % (badge or "nothing"))
    by_hand = "\n".join(documented.commands(guide, documented.BY_HAND[1]))
    require(re.findall(r"^version=(.*)$", by_hand, re.M) == [version], "the guide installs another version by hand")
    require(re.findall(r"nokori-meter-(\d+\.\d+\.\d+)", by_hand) and set(re.findall(r"nokori-meter-(\d+\.\d+\.\d+)", by_hand)) == {version}, "the guide links another version")
    pinned = "\n".join(documented.commands(guide, documented.PINNED[1]))
    require(re.fullmatch(r"mise use -g github:%s@%s\n?" % (re.escape(documented.REPOSITORY), shown), pinned), "the guide's fixed version is another one: %s" % pinned)
    unpinned = "\n".join(documented.commands(readme, documented.UNPINNED[1]))
    require(re.fullmatch(r"mise use -g github:%s\n?" % re.escape(documented.REPOSITORY), unpinned), "the README's mise command is another one: %s" % unpinned)
    tests = file("test/Test/Executable.hs")
    require(set(re.findall(r"nokori (\d+\.\d+\.\d+)\\n", tests)) == {version}, "the tests expect another version")


def check_source(checkout, tag):
    version = package.declared_version(checkout)
    require(not tag or tag == "v" + version, "the source declares %s, the tag is %s" % (version, tag))
    require(package.asset_name("v" + version, "linux-x64") == "%s-v%s-linux-x64.tar.gz" % (PRODUCT, version), "the archives have other names")
    check_versions(checkout, version)
    inventory.reviewed(lock.LOCK)
    lock.read_lock()
    package.relinking()
    return "v" + version


def main():
    try:
        if sys.argv[1:] == ["decide"]:
            given = read(os.environ)
            hub = github.GitHub(given["repository"], os.environ.get("GH_TOKEN"))
            for item in decide(given, hub.commit).items():
                print("%s=%s" % item)
        elif len(sys.argv) == 4 and sys.argv[1] == "source":
            print("release_tag=" + check_source(sys.argv[2], sys.argv[3]))
        else:
            sys.exit(__doc__)
    except Refused as e:
        sys.exit("preflight: %s" % e)


if __name__ == "__main__":
    main()
