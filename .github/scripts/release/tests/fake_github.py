"""A GitHub on this machine: enough of its REST API for the release scripts, over real HTTP, with faults on demand."""

import calendar
import hashlib
import http.server
import json
import re
import threading
import time
import urllib.parse

from common import sha256_bytes


class FakeGitHub:
    def __init__(self, repo="o/r"):
        self.repo = repo
        self.refs, self.tags, self.releases, self.data = {}, {}, [], {}
        self.said, self.line_end = {}, "\n"   # what a tag object says besides what it names
        self.log = []       # (method, path, had a token)
        self.fault = {}     # (method, regular expression) -> function(handler, number of this call) -> True when it answered
        self.before = None  # called with (method, path) before each answer: somebody else at work
        self.lose = None    # (how, regular expression) for one write: "answer", it is done and nobody says so; "request", it is kept in `held`
        self.held = []      # writes that have not arrived; `arrive` does them
        self.more = None    # called with (handler, method, path, data) -> True when it answered
        self.id, self.main, self.push, self.login, self.runs = 7, "", True, "publisher", []
        self.time = "2026-12-23T12:00:00Z"
        self.next_id = 100
        hub = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            mute = False

            def answer(self, status, body=b"", headers=()):
                if self.mute:
                    self.close_connection = True
                    return
                body = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                for k, v in headers:
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def handle_one(self, method):
                data = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                hub.log.append((method, self.path, "Authorization" in self.headers))
                if hub.before:
                    hub.before(method, self.path)
                for (m, pattern), fault in hub.fault.items():
                    if m == method and re.search(pattern, self.path):
                        if fault(self, sum(1 for l in hub.log if l[0] == m and re.search(pattern, l[1]))):
                            return
                if method != "GET" and hub.lose and re.search(hub.lose[1], self.path):
                    how, hub.lose, self.mute = hub.lose[0], None, True
                    if how == "request":
                        hub.held.append((method, self.path, data))
                        return self.answer(0)
                hub.serve(self, method, data)

            def do_PATCH(self):
                self.handle_one("PATCH")

            def do_GET(self):
                self.handle_one("GET")

            def do_POST(self):
                self.handle_one("POST")

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.server.server_port
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()

    def arrive(self):
        """What was held comes after all."""
        class Nobody:
            def answer(self, *_a):
                pass
        for method, path, data in self.held:
            h = Nobody()
            h.path = path
            self.serve(h, method, data)
        self.held = []

    def writes(self):
        return [(m, p.split("?")[0].replace("/repos/%s/" % self.repo, "")) for m, p, _t in self.log if m != "GET"]

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    # ---- what is there

    def tag(self, name, commit, annotated=True):
        if annotated:
            self.refs[name] = {"type": "tag", "sha": self.tag_object(name, commit, "theirs", {"name": "x", "email": "x@invalid", "date": "2026-12-20T00:00:00Z"})}
        else:
            self.refs[name] = {"type": "commit", "sha": commit}

    def tag_object(self, name, commit, message, tagger):
        """Named as git names it: the time is a whole second in UTC, and the message ends its line."""
        seconds = calendar.timegm(time.strptime(tagger["date"], "%Y-%m-%dT%H:%M:%SZ"))
        text = "object %s\ntype commit\ntag %s\ntagger %s <%s> %d +0000\n\n%s%s" % (commit, name, tagger["name"], tagger["email"], seconds, message, self.line_end)
        sha = hashlib.sha1(("tag %d\0%s" % (len(text.encode()), text)).encode()).hexdigest()
        self.tags[sha] = {"type": "commit", "sha": commit}
        self.said[sha] = {"tag": name, "sha": sha, "message": message + self.line_end, "tagger": tagger}
        return sha

    def release(self, tag, draft=True, **more):
        self.next_id += 1
        r = dict({"id": self.next_id, "tag_name": tag, "draft": draft, "prerelease": False, "immutable": False, "assets": [], "published_at": None if draft else "2026-12-23T00:00:00Z", "author": {"login": "somebody"}}, **more)
        self.releases.append(r)
        return r

    def asset(self, release, name, data, **more):
        self.next_id += 1
        a = dict({"id": self.next_id, "name": name, "size": len(data), "state": "uploaded", "digest": "sha256:" + sha256_bytes(data)}, **more)
        self.data[a["id"]] = data
        release["assets"].append(a)
        return a

    # ---- answers

    def serve(self, h, method, data):
        if self.more and self.more(h, method, h.path.split("?")[0], data):
            return None
        url = urllib.parse.urlsplit(h.path)
        query = urllib.parse.parse_qs(url.query)
        base = "/repos/%s/" % self.repo
        if url.path.startswith("/storage/"):
            return h.answer(200, self.data[int(url.path.rsplit("/", 1)[1])])
        if not url.path.startswith(base):
            return h.answer(404, {"message": "Not Found"})
        path = url.path[len(base):]
        if method != "GET" and not re.fullmatch(r"releases/\d+/assets", path):
            return self.write(h, method, path, json.loads(data))
        found = re.fullmatch(r"git/ref/tags/(.+)", path)
        if found and found.group(1) in self.refs:
            return h.answer(200, {"ref": "refs/tags/" + found.group(1), "object": self.refs[found.group(1)]})
        found = re.fullmatch(r"git/tags/(\w+)", path)
        if found and found.group(1) in self.tags:
            return h.answer(200, dict(self.said.get(found.group(1), {}), object=self.tags[found.group(1)]))
        if path == "releases":
            size, page = int(query["per_page"][0]), int(query["page"][0])
            return h.answer(200, self.releases[size * (page - 1):size * page])
        found = re.fullmatch(r"releases/tags/(.+)", path)
        if found:
            public = [r for r in self.releases if r["tag_name"] == found.group(1) and not r["draft"]]
            return h.answer(200, public[0]) if public else h.answer(404, {"message": "Not Found"})
        found = re.fullmatch(r"releases/(\d+)", path)
        for r in self.releases:
            if found and r["id"] == int(found.group(1)):
                return h.answer(200, r)
        found = re.fullmatch(r"releases/(\d+)/assets", path)
        if found and method == "POST":
            release = next(r for r in self.releases if r["id"] == int(found.group(1)))
            name = query["name"][0]
            if any(a["name"] == name for a in release["assets"]):
                return h.answer(422, {"message": "already_exists"})
            return h.answer(201, self.asset(release, name, data))
        found = re.fullmatch(r"releases/assets/(\d+)", path)
        if found and int(found.group(1)) in self.data:
            return h.answer(302, b"", [("Location", "%s/storage/%s" % (self.url, found.group(1)))])
        return h.answer(404, {"message": "Not Found"})

    def write(self, h, method, path, given):
        """The writes of the publisher, as GitHub's description of its API gives them."""
        if (method, path) == ("POST", "git/tags"):
            if set(given) != {"tag", "object", "type", "message", "tagger"} or given["type"] != "commit":
                return h.answer(422, {"message": "Validation Failed"})
            sha = self.tag_object(given["tag"], given["object"], given["message"], given["tagger"])
            return h.answer(201, dict(self.said[sha], object=self.tags[sha]))
        if (method, path) == ("POST", "git/refs"):
            name = given["ref"].replace("refs/tags/", "", 1)
            if name in self.refs or given["sha"] not in self.tags:
                return h.answer(422, {"message": "Reference already exists"})
            self.refs[name] = {"type": "tag", "sha": given["sha"]}
            return h.answer(201, {"ref": given["ref"], "object": self.refs[name]})
        if (method, path) == ("POST", "releases"):
            return h.answer(201, self.release(given["tag_name"], given["draft"], name=given["name"], body=given["body"], prerelease=given["prerelease"], author={"login": self.login}))
        found = re.fullmatch(r"releases/(\d+)", path)
        if method == "PATCH" and found:
            release = next(r for r in self.releases if r["id"] == int(found.group(1)))
            release.update({k: v for k, v in given.items() if k != "make_latest"}, latest=given.get("make_latest") == "true")
            if not release["draft"]:
                release["published_at"] = self.time
            return h.answer(200, release)
        if method == "POST" and re.fullmatch(r"actions/workflows/[\w.-]+/dispatches", path):
            i, ref = given["inputs"], given["ref"]
            # A run has the commit of the ref that it was started on, and for an annotated tag the commit that it names.
            started = self.main if ref == "main" else self.tags[self.refs[ref]["sha"]]["sha"] if ref in self.refs else None
            if started is None:
                return h.answer(422, {"message": "No ref found for: " + ref})
            self.next_run = getattr(self, "next_run", 899) + 1
            self.runs.append({"id": self.next_run, "run_attempt": 1, "path": ".github/workflows/" + path.split("/")[2], "event": "workflow_dispatch", "head_sha": started, "head_branch": ref, "status": "queued", "conclusion": None,
                              "display_title": "%s %s %s" % (i["action"], i["release_tag"], i["request"]), "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "repository": {"full_name": self.repo}, "inputs of the test": i})
            return h.answer(200, {"workflow_run_id": self.next_run, "run_url": "x", "html_url": "x"}) if given.get("return_run_details") else h.answer(204)
        found = re.fullmatch(r"actions/runs/(\d+)/rerun", path)
        if method == "POST" and found:
            run = next(r for r in self.runs if r["id"] == int(found.group(1)))
            if run["status"] != "completed":
                return h.answer(403, {"message": "This workflow is already running"})
            run.update(run_attempt=run["run_attempt"] + 1, status="queued", conclusion=None)
            return h.answer(201, {})
        return h.answer(404, {"message": "Not Found"})
