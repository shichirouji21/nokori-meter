"""The upstream files that the notices rest on: fetching them, checking who they are, and reading them.

  python3 sources.py fetch --into DIR
      fetches what DIR does not hold yet of NOTICE_SOURCES in pins.py, each file against its pin

An address names a text: KEY:PATH, or KEY:PATH:FIRST-LAST for some lines of a file. KEY is one of NOTICE_SOURCES (where
that is a single file, PATH is empty), hackage/NAME-VERSION for a package of the lock, gmp, or libffi, which is an archive inside
GHC's. scan.py and notices.py read through this module. The code that writes the notices (inventory.py) does not."""

import argparse
import gzip
import hashlib
import io
import json
import lzma
import os
import re
import sys
import tarfile
import zlib

import lock
import pins
from common import Refused, fetch, read_text, require, sha256_bytes

LIBFFI = "libffi-tarballs/libffi-3.4.6.tar.gz"


def git_blob(data):
    """The id that git gives a file with this content."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def fetch_all(into):
    """Puts every source of the notices into a directory. A refusal says whether its address did not answer or answered
    with something else, because only the first is a reason to try again later."""
    ledger = os.path.join(into, "acquisitions.jsonl")
    for source in pins.NOTICE_SOURCES.values():
        try:
            fetch((source.url,), source.sha256, os.path.join(into, source.file), ledger)
        except Refused as e:
            tried = [t for t in map(json.loads, read_text(ledger).splitlines()) if t["url"] == source.url] if os.path.exists(ledger) else []
            how = ["curl ended with %d" % t["curl"] if t["curl"] else "it answered with other content, %s" % t["sha256"] for t in tried]
            raise Refused("%s. %s: %s" % (e, source.url, "; ".join(how) or "not tried"))


def plain(data):
    """What is in a .gz or .xz. Whole and at once: a link in a compressed archive leads back, and each step back would
    start again at the beginning."""
    return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else lzma.decompress(data)


def members(data, name):
    """{path: content} of a source archive, without its one top directory. A hard link is a file: GHC's archive has most
    modules of containers as links. Anything that is neither a file, a link to one nor a directory ends the reading."""
    found, tops = {}, set()
    try:
        with tarfile.open(fileobj=io.BytesIO(plain(data)), mode="r:") as t:
            for m in t:
                top, _, path = m.name.partition("/")
                tops.add(top)
                if m.isdir():
                    continue
                require(m.isreg() or m.islnk(), "%s has the member %s, which is no file" % (name, m.name))
                content = t.extractfile(m).read()
                # unix-time names four files twice, with the same content.
                require(path and found.get(path, content) == content, "%s has the member %s in two forms, or beside its directory" % (name, m.name))
                found[path] = content
    except (tarfile.TarError, lzma.LZMAError, zlib.error, EOFError, OSError, KeyError) as e:
        raise Refused("%s cannot be read: %s" % (name, e))
    require(len(tops) == 1 and found, "%s has %d top directories" % (name, len(tops)))
    return found


class Sources:
    """Source evidence: every file is compared with its pin or the lock when it is first read, in this very run.

    `fetched` is the directory that `fetch` filled. `packages` has the locked archives and `gmp` is GMP's archive; an
    archive of a release brings both itself."""

    def __init__(self, fetched, packages, gmp, locked=None):
        self.fetched, self.packages, self.gmp = fetched, packages, gmp
        self.locked = {"%s-%s" % (p.name, p.version): p.source for p in (lock.read_lock() if locked is None else locked)}
        self.held = {}

    def raw(self, key):
        """The checked bytes of a source file."""
        if key.startswith("hackage/"):
            name = key[len("hackage/"):]
            require(name in self.locked, "%s is not in the lock" % name)
            return self.checked(os.path.join(self.packages, name + ".tar.gz"), self.locked[name], key)
        if key == "gmp":
            return self.checked(self.gmp, pins.GMP_SHA256, key)
        require(key in pins.NOTICE_SOURCES, "no source has the name %s" % key)
        source = pins.NOTICE_SOURCES[key]
        data = self.checked(os.path.join(self.fetched, source.file), source.sha256, key)
        require(not source.blob or git_blob(data) == source.blob, "the source %s is not the file of its commit" % key)
        return data

    @staticmethod
    def checked(path, sha256, key):
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError as e:
            raise Refused("the source %s cannot be read: %s" % (key, e))
        require(sha256_bytes(data) == sha256, "the source %s is not the pinned one" % key)
        return data

    def tree(self, key):
        """{path: content} of a source archive."""
        if key not in self.held:
            self.held[key] = members(self.tree("ghc")[LIBFFI] if key == "libffi" else self.raw(key), key)
        return self.held[key]

    def text(self, address):
        """The bytes that an address names."""
        key, _, rest = address.partition(":")
        path, _, lines = rest.partition(":")
        if path:
            require(path in self.tree(key), "%s has no file %s" % (key, path))
        data = self.tree(key)[path] if path else self.raw(key)
        if not lines:
            return data
        found = re.fullmatch(r"([1-9]\d*)-([1-9]\d*)", lines)
        require(found, "no lines of a file: %s" % address)
        first, last = int(found.group(1)), int(found.group(2))
        held = data.splitlines(keepends=True)
        require(first <= last <= len(held), "%s has %d lines, not %s" % (path or key, len(held), lines))
        return b"".join(held[first - 1:last])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("fetch",))
    ap.add_argument("--into", required=True)
    a = ap.parse_args()
    try:
        fetch_all(os.path.abspath(a.into))
    except Refused as e:
        sys.exit("sources: %s" % e)


if __name__ == "__main__":
    main()
