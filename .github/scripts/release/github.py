"""Reads a release on GitHub, and fills an empty draft. It never makes a tag or a release, never publishes,
replaces or deletes anything, and tries no write twice.

  python3 github.py commit  --repo OWNER/NAME --tag vX.Y.Z
      the commit of an annotated tag
  python3 github.py draft   --repo OWNER/NAME --tag vX.Y.Z --commit SHA
      the id of the tag's one draft, if it is empty
  python3 github.py attach  --repo OWNER/NAME --tag vX.Y.Z --commit SHA --id ID --bundle DIR
      sends the five files of the bundle to that draft, reads all of them back and compares
  python3 github.py inspect --repo OWNER/NAME --tag vX.Y.Z --commit SHA --id ID --bundle DIR [--published]
      compares a filled draft, or with --published the public release, with the bundle; writes nothing

  python3 github.py run     --repo OWNER/NAME --tag vX.Y.Z --commit SHA --action ACTION --tooling SHA (--id RUN | --since TIME)
      the id, attempt and state of the one run of the release workflow that was started with these inputs; with
      --since instead of --id it is looked for among the runs created from then on

The token is GH_TOKEN. GitHub shows drafts only in the list of releases, and only to who may write."""

import argparse
import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

import collect
from common import Refused, require, sha256_bytes, sha256_file

PAGES = 50
WORKFLOW = ".github/workflows/release-binaries.yml"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args):
        return None


class GitHub:
    """GitHub's REST API. The token goes to the API and to the upload address, and nowhere a redirect leads."""

    def __init__(self, repo, token, api="https://api.github.com", uploads="https://uploads.github.com"):
        require(re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", repo or ""), "not a repository: %r" % repo)
        self.repo, self.token, self.api, self.uploads = repo, token, api, uploads
        self.opener = urllib.request.build_opener(NoRedirect)

    def request(self, method, url, accept="application/vnd.github+json", data=None, token=True):
        headers = {"Accept": accept, "User-Agent": "nokori-meter-release", "X-GitHub-Api-Version": "2022-11-28"}
        if token and self.token:
            headers["Authorization"] = "Bearer " + self.token
        if data is not None:
            headers["Content-Type"] = "application/octet-stream"
        try:
            with self.opener.open(urllib.request.Request(url, data=data, headers=headers, method=method), timeout=300) as answer:
                return answer.status, answer.headers, answer.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()
        except (OSError, http.client.HTTPException) as e:
            raise Refused("GitHub: %s %s: no answer (%s)" % (method, url, e))

    def get(self, path):
        url = "%s/repos/%s/%s" % (self.api, self.repo, path)
        status, _headers, body = self.request("GET", url)
        require(status == 200, "GitHub: GET %s answers %d: %s" % (path, status, body[:200].decode("utf-8", "replace")))
        try:
            return json.loads(body)
        except ValueError:
            raise Refused("GitHub: GET %s answers something that is not JSON" % path)

    # ---- tags and releases

    def commit(self, tag):
        """The commit that an annotated tag names, through tags of tags if need be."""
        require(re.fullmatch(r"v\d+\.\d+\.\d+", tag), "not a release tag: %r" % tag)
        ref = self.get("git/ref/tags/" + tag)
        require(isinstance(ref, dict) and ref.get("ref") == "refs/tags/" + tag, "GitHub answers with another ref than %s" % tag)
        held = ref["object"]
        require(held["type"] == "tag", "%s is not an annotated tag" % tag)
        for _ in range(5):
            if held["type"] != "tag":
                break
            held = self.get("git/tags/" + held["sha"])["object"]
        require(held["type"] == "commit" and re.fullmatch(r"[0-9a-f]{40}", held["sha"]), "%s names a %s" % (tag, held["type"]))
        return held["sha"]

    def require_commit(self, tag, commit):
        now = self.commit(tag)
        require(now == commit, "%s names the commit %s, not %s" % (tag, now, commit))

    def releases(self):
        found = []
        for page in range(1, PAGES + 1):
            held = self.get("releases?per_page=100&page=%d" % page)
            require(isinstance(held, list), "GitHub's list of releases is no list")
            if not held:
                return found
            found += held
        raise Refused("the list of releases does not end")

    def draft(self, tag, commit):
        self.require_commit(tag, commit)
        matching = [r for r in self.releases() if r["tag_name"] == tag]
        require(len(matching) == 1, "%d releases for %s; exactly one is needed" % (len(matching), tag))
        check_release(matching[0], tag, matching[0]["id"], {}, draft=True)
        return matching[0]["id"]

    def release(self, release_id):
        require(re.fullmatch(r"[1-9]\d*", str(release_id)), "not the id of a release: %r" % release_id)
        return self.get("releases/%s" % release_id)

    def download(self, asset):
        """The bytes of an asset, from GitHub's storage without the token."""
        url = "%s/repos/%s/releases/assets/%d" % (self.api, self.repo, asset["id"])
        status, headers, body = self.request("GET", url, accept="application/octet-stream")
        for _ in range(5):
            if status not in (301, 302, 303, 307, 308):
                break
            url = urllib.parse.urljoin(url, headers.get("Location") or "")
            require(url.startswith("https://") or url.startswith(self.api + "/"), "%s is offered at %s" % (asset["name"], url.split("?")[0]))
            status, headers, body = self.request("GET", url, accept="*/*", token=False)
        require(status == 200, "%s cannot be downloaded: %d" % (asset["name"], status))
        return body

    # ---- runs of the release workflow

    def run(self, action, tag, commit, tooling, run_id=None, since=None):
        """The one run with these inputs. A run is known by what it is, never by being the newest."""
        title = "%s %s %s" % (action, tag, commit)
        fits = lambda r: (r.get("path") or "").split("@")[0] == WORKFLOW and r.get("event") == "workflow_dispatch" and r.get("head_sha") == tooling \
            and r.get("display_title") == title and (r.get("repository") or {}).get("full_name") == self.repo
        if run_id:
            require(re.fullmatch(r"[1-9]\d*", str(run_id)), "not the id of a run: %r" % run_id)
            found = self.get("actions/runs/%s" % run_id)
            require(str(found.get("id")) == str(run_id) and fits(found), "run %s is %r of %s at %s, not %r at %s" % (run_id, found.get("display_title"), found.get("path"), found.get("head_sha"), title, tooling))
            return found
        require(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", since or ""), "--since needs a time like 2026-12-23T10:00:00Z")
        found, page = [], 1
        while True:
            held = self.get("actions/workflows/%s/runs?event=workflow_dispatch&created=%s&per_page=100&page=%d" % (WORKFLOW.rsplit("/", 1)[1], urllib.parse.quote(">=" + since), page))
            require(isinstance(held.get("workflow_runs"), list) and page <= PAGES, "GitHub's list of runs cannot be read")
            if not held["workflow_runs"]:
                break
            found += [r for r in held["workflow_runs"] if fits(r) and (r.get("created_at") or "") >= since]
            page += 1
        require(len(found) == 1, "%d runs %r at %s since %s; exactly one is needed" % (len(found), title, tooling, since))
        return found[0]

    # ---- the one that writes

    def attach(self, tag, commit, release_id, bundle, say=print):
        digests = files_of(bundle, tag)
        sent = {}
        for name in sorted(digests):
            # Again before each file: nobody else may be changing the release, and this is how it would show.
            self.require_commit(tag, commit)
            check_release(self.release(release_id), tag, release_id, sent, draft=True)
            with open(os.path.join(bundle, name), "rb") as f:
                data = f.read()
            require(sha256_bytes(data) == digests[name], "%s changed" % name)
            url = "%s/repos/%s/releases/%s/assets?name=%s" % (self.uploads, self.repo, release_id, urllib.parse.quote(name))
            try:
                status, _headers, body = self.request("POST", url, data=data)
                require(status == 201, "sending %s was answered with %d: %s" % (name, status, body[:200].decode("utf-8", "replace")))
                sent[name] = digests[name]
                check_release(self.release(release_id), tag, release_id, sent, draft=True)
            except Refused as e:
                raise Refused("%s\nThe draft may hold part of the files. Nothing was tried again. %s" % (e, self.holdings(release_id)))
            say("attached %s" % name)
        self.compare(tag, commit, release_id, bundle, draft=True, say=say)

    def holdings(self, release_id):
        try:
            assets = self.release(release_id)["assets"]
            return "It holds: %s" % ("; ".join("%s, %s bytes, %s, %s" % (a["name"], a["size"], a["state"], a.get("digest")) for a in assets) or "nothing")
        except (Refused, KeyError, TypeError) as e:
            return "What it holds is not known: %s" % e

    def compare(self, tag, commit, release_id, bundle, draft, say=print):
        digests = files_of(bundle, tag)
        self.require_commit(tag, commit)
        release = self.release(release_id)
        check_release(release, tag, release_id, digests, draft)
        for asset in release["assets"]:
            got = sha256_bytes(self.download(asset))
            require(got == digests[asset["name"]], "%s downloads with the checksum %s, not %s" % (asset["name"], got, digests[asset["name"]]))
            say("the same after a download: %s  %s" % (got, asset["name"]))
        check_release(self.release(release_id), tag, release_id, digests, draft)


def files_of(bundle, tag):
    """All five files of a checked bundle with their checksums."""
    digests = collect.check_bundle(bundle, tag)
    return dict(digests, SHA256SUMS=sha256_file(os.path.join(bundle, "SHA256SUMS")))


def check_release(release, tag, release_id, digests, draft):
    """Refuses a release that is not this one, in this state, with exactly these files."""
    require(isinstance(release, dict) and isinstance(release.get("assets"), list), "GitHub's answer is no release")
    require(str(release.get("id")) == str(release_id) and release.get("tag_name") == tag, "release %s is for %s" % (release.get("id"), release.get("tag_name")))
    require(release.get("draft") is draft, "the release of %s is %s" % (tag, "published; its files are final" if draft else "still a draft"))
    require(not draft or not release.get("immutable"), "the release of %s cannot be changed" % tag)
    require(not release.get("prerelease"), "the release of %s is a prerelease" % tag)
    names = [a["name"] for a in release["assets"]]
    require(sorted(names) == sorted(digests), "the release of %s holds %s; expected: %s" % (tag, ", ".join(sorted(names)) or "nothing", ", ".join(sorted(digests)) or "nothing"))
    for a in release["assets"]:
        require(a.get("state") == "uploaded" and a.get("digest") == "sha256:" + digests[a["name"]], "%s is %s with %s, not sha256:%s" % (a["name"], a.get("state"), a.get("digest"), digests[a["name"]]))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("commit", "draft", "attach", "inspect", "run"))
    ap.add_argument("--repo", required=True)
    ap.add_argument("--tag", required=True)
    for name in ("commit", "id", "bundle", "action", "tooling", "since"):
        ap.add_argument("--" + name, dest="given_" + name)
    ap.add_argument("--published", action="store_true")
    a = ap.parse_args()
    try:
        hub = GitHub(a.repo, os.environ.get("GH_TOKEN"))
        require(a.command == "commit" or re.fullmatch(r"[0-9a-f]{40}", a.given_commit or ""), "--commit needs a full commit")
        require(a.command in ("commit", "draft", "run") or (a.given_id and a.given_bundle), "--id and --bundle are needed")
        if a.command == "commit":
            print(hub.commit(a.tag))
        elif a.command == "draft":
            print(hub.draft(a.tag, a.given_commit))
        elif a.command == "run":
            require(a.given_action and a.given_tooling and bool(a.given_id) != bool(a.given_since), "--action, --tooling and one of --id and --since are needed")
            r = hub.run(a.given_action, a.tag, a.given_commit, a.given_tooling, a.given_id, a.given_since)
            print("%s attempt %s, %s, %s" % (r["id"], r["run_attempt"], r["status"], r["conclusion"] or "no conclusion yet"))
        elif a.command == "attach":
            hub.attach(a.tag, a.given_commit, a.given_id, a.given_bundle)
            print("the draft of %s holds the bundle; it is not published" % a.tag)
        else:
            hub.compare(a.tag, a.given_commit, a.given_id, a.given_bundle, draft=not a.published)
            print("the %s of %s is the bundle" % ("public release" if a.published else "draft", a.tag))
    except Refused as e:
        sys.exit("github: refused: %s" % e)


if __name__ == "__main__":
    main()
