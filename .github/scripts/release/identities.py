"""Compares the programs inside a release's archives with those that were tested and approved.

  python3 identities.py approve COLLECTION_JSON... > approved.json
      the checksums of the launcher, the program and the certificates of each target, from the receipts of the runs
      that tested them; several runs may have given several forms of one program
  python3 identities.py check --approved approved.json --bundle DIR --tag vX.Y.Z
      refuses an archive with a program that is not among them

One commit can give more than one program, so the same commit is no proof. A checksum that is not approved says
neither that the program is bad nor that it is good: somebody has to look before it is published."""

import argparse
import json
import os
import re
import sys

import collect
import package
import verify
from common import TARGETS, Refused, read_text, require

PLACES = (verify.LAUNCHER, verify.PROGRAM, verify.BUNDLE)


def approve(collections):
    require(collections, "no collection is given")
    first = {k: collections[0].get(k) for k in ("tag", "source_sha")}
    approved = dict(first, programs={t: {p: [] for p in PLACES} for t in TARGETS}, runs=[])
    for c in collections:
        require({k: c.get(k) for k in first} == first and all(first.values()), "the collections are not of one commit and version")
        require(sorted(c.get("programs") or {}) == sorted(TARGETS), "a collection is for %s; exactly %s is needed" % (", ".join(sorted(c.get("programs") or {})) or "nothing", ", ".join(TARGETS)))
        approved["runs"].append(c["run"])
        for target in TARGETS:
            for place in PLACES:
                digest = c["programs"][target].get(place)
                require(isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest), "a collection has no checksum of %s for %s" % (place, target))
                if digest not in approved["programs"][target][place]:
                    approved["programs"][target][place].append(digest)
    return approved


def check(approved, bundle, tag):
    """Lines for the record; Refused, with the whole comparison, when anything is not approved."""
    require(approved.get("tag") == tag, "the approved programs are those of %s" % approved.get("tag"))
    collect.check_bundle(bundle, tag)
    lines, unknown = [], 0
    for target in TARGETS:
        held, info = collect.inner_programs(os.path.join(bundle, package.asset_name(tag, target)))
        require(info.get("source_sha") == approved["source_sha"], "the archive for %s is from the commit %s" % (target, info.get("source_sha")))
        for place in PLACES:
            known = held[place] in approved["programs"][target][place]
            unknown += not known
            lines.append("%-8s %-11s %-34s %s" % ("approved" if known else "UNKNOWN", target, place, held[place]))
    require(not unknown, "%d files are not approved; do not publish before they were assessed\n%s" % (unknown, "\n".join(lines)))
    return lines


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("approve", "check"))
    ap.add_argument("collections", nargs="*")
    for name in ("approved", "bundle", "tag"):
        ap.add_argument("--" + name)
    a = ap.parse_args()
    try:
        if a.what == "approve":
            print(json.dumps(approve([json.loads(read_text(c)) for c in a.collections]), indent=2, sort_keys=True))
        else:
            require(a.approved and a.bundle and a.tag and not a.collections, "check needs --approved, --bundle and --tag")
            print("\n".join(check(json.loads(read_text(a.approved)), a.bundle, a.tag)))
    except Refused as e:
        sys.exit("identities: %s" % e)


if __name__ == "__main__":
    main()
