"""Turns the four checked archives of one run into the five files of a release.

  python3 collect.py --input DIR --bundle DIR --evidence DIR --source-sha SHA --tooling-sha SHA --tag vX.Y.Z
                     --state candidate|tagged --run RUN_JSON

--input has one directory for each target, with that target's archive and its receipt, as their jobs left them.
They are taken only together: the same run and attempt, commits, tag and state, one for each target, and bytes
that are still those of the receipt. The bundle is the archives and SHA256SUMS; the receipts go to --evidence."""

import argparse
import json
import os
import re
import shutil
import sys
import tarfile

import package
import verify
from common import PRODUCT, TARGETS, Refused, read_text, require, sha256_bytes, sha256_file, write_json, write_text

SHA256 = re.compile(r"[0-9a-f]{64}")


def manifest(digests):
    """SHA256SUMS: {name: digest}, in the order of the names."""
    return "".join("%s  %s\n" % (digests[n], n) for n in sorted(digests))


def read_manifest(text, tag):
    """The digests of a SHA256SUMS that names exactly the four archives, each once."""
    digests = {}
    for line in text.splitlines():
        found = re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9][A-Za-z0-9._-]*)", line)
        require(found and found.group(2) not in digests, "SHA256SUMS has the line %r" % line)
        digests[found.group(2)] = found.group(1)
    require(sorted(digests) == sorted(package.asset_name(tag, t) for t in TARGETS), "SHA256SUMS names %s" % (", ".join(sorted(digests)) or "nothing"))
    require(text == manifest(digests), "SHA256SUMS is not in its form")
    return digests


def check_receipt(receipt, target, expected):
    require(isinstance(receipt, dict), "the receipt for %s is no receipt" % target)
    name = package.asset_name(expected["tag"], target)
    wanted = dict(expected, product=PRODUCT, target=target, archive=name)
    wrong = sorted(k for k, v in wanted.items() if receipt.get(k) != v)
    require(not wrong, "the receipt for %s is about something else: %s" % (target, ", ".join("%s is %s" % (k, json.dumps(receipt.get(k), sort_keys=True)) for k in wrong)))
    require(isinstance(receipt.get("sha256"), str) and SHA256.fullmatch(receipt["sha256"]), "the receipt for %s has no checksum" % target)
    checks = receipt.get("checks")
    require(isinstance(checks, dict) and checks.get("relinked") is True and all(isinstance(checks.get(k), int) and not isinstance(checks[k], bool) and checks[k] > 0 for k in ("controls", "suite"))
            and isinstance(checks.get("runtime"), dict) and checks["runtime"], "the receipt for %s does not say what was checked" % target)


def inner_programs(path):
    """The checksums of the executables and certificates in an archive, from its bytes, and what it says it is."""
    with tarfile.open(path, "r:gz") as t:
        read = lambda name: t.extractfile(name).read()
        try:
            return ({p: sha256_bytes(read(p)) for p in (verify.LAUNCHER, verify.PROGRAM, verify.BUNDLE)}, json.loads(read("licenses/BUILD-INFO.json")))
        except (KeyError, AttributeError, ValueError) as e:
            raise Refused("%s is not an archive of this product: %s" % (os.path.basename(path), e))


def collect(source, bundle, evidence, expected):
    found = sorted(os.listdir(source))
    require(found == sorted(TARGETS), "the input is for %s; exactly %s is needed" % (", ".join(found) or "nothing", ", ".join(TARGETS)))
    taken, receipts = {}, {}
    for target in TARGETS:
        directory, name = os.path.join(source, target), package.asset_name(expected["tag"], target)
        held = sorted(os.listdir(directory))
        require(held == [name, name + ".receipt.json"], "%s left %s" % (target, ", ".join(held) or "nothing"))
        try:
            receipt = json.loads(read_text(os.path.join(directory, name + ".receipt.json")))
        except ValueError as e:
            raise Refused("the receipt for %s cannot be read: %s" % (target, e))
        check_receipt(receipt, target, expected)
        digest = sha256_file(os.path.join(directory, name))
        require(digest == receipt["sha256"], "the archive for %s is not the one that was checked" % target)
        programs, info = inner_programs(os.path.join(directory, name))
        require(programs == receipt.get("programs"), "the programs in the archive for %s are not those of its receipt" % target)
        require((info.get("target"), info.get("source_sha"), info.get("tooling_sha")) == (target, expected["source_sha"], expected["tooling_sha"]), "the archive for %s says it is another build" % target)
        taken[name], receipts[target] = digest, receipt
    require(len(set(taken.values())) == len(TARGETS), "two targets have the same archive")
    os.makedirs(bundle)
    for target in TARGETS:
        name = package.asset_name(expected["tag"], target)
        shutil.copy(os.path.join(source, target, name), os.path.join(bundle, name))
    write_text(os.path.join(bundle, "SHA256SUMS"), manifest(taken))
    digests = check_bundle(bundle, expected["tag"])
    require(digests == taken, "the bundle changed while it was made")
    summary = dict(expected, manifest_sha256=sha256_file(os.path.join(bundle, "SHA256SUMS")), archives=taken, receipts=receipts,
                   programs={t: receipts[t]["programs"] for t in TARGETS})
    write_json(os.path.join(evidence, "collection.json"), summary)
    return summary


def check_bundle(directory, tag):
    """The digests of a bundle's archives; it must be exactly the five files, and each what SHA256SUMS says."""
    names = sorted(os.listdir(directory))
    require(names == sorted([package.asset_name(tag, t) for t in TARGETS] + ["SHA256SUMS"]), "the bundle holds %s" % ", ".join(names))
    digests = read_manifest(read_text(os.path.join(directory, "SHA256SUMS")), tag)
    for name, digest in digests.items():
        require(sha256_file(os.path.join(directory, name)) == digest, "%s is not what SHA256SUMS says" % name)
    return digests


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("input", "bundle", "evidence", "source-sha", "tooling-sha", "tag", "run"):
        ap.add_argument("--" + name, required=True)
    ap.add_argument("--state", choices=("candidate", "tagged"), required=True)
    a = ap.parse_args()
    try:
        summary = collect(a.input, a.bundle, a.evidence, {"tag": a.tag, "state": a.state, "source_sha": a.source_sha, "tooling_sha": a.tooling_sha, "run": json.loads(a.run)})
        print(read_text(os.path.join(a.bundle, "SHA256SUMS")) + "SHA256SUMS itself: " + summary["manifest_sha256"])
    except Refused as e:
        sys.exit("collect: %s" % e)


if __name__ == "__main__":
    main()
