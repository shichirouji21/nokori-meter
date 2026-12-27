"""Checks a finished archive on the platform it is for and writes a receipt for its bytes.

  python3 check.py --archive FILE --source CHECKOUT --source-sha SHA --tooling-sha SHA --tag vX.Y.Z
                   --state candidate|tagged --build DIR --downloads DIR --evidence DIR --run RUN_JSON

--build is the directory that package.py filled. --downloads is where the upstream sources of the notices are, or where
they are fetched to; each is compared with its pin here. --run is a JSON object that says which run this is (repository,
workflow run, attempt, mode); it goes into the receipt as it is. What was unpacked from the archive is what is
checked and run, and the archive has the same checksum before and after. No receipt is written unless every check
ran and passed; what was seen until a failure is in the evidence."""

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import time

import archive
import binary
import build
import collect
import controls
import package
import runtime
import sources
import verify
from common import PRODUCT, Refused, host_target, require, sha256_file, write_json, write_text

def check_relinked(out, shipped, place, scratch, version):
    """The program that was linked with a changed GMP runs that GMP, and neither program has another one."""
    program = os.path.join(scratch, "relinked-nokori")
    shutil.copy(os.path.join(out, "relinked/nokori"), program)
    env = {"HOME": scratch, "PATH": "", "CLAUDE_SECURESTORAGE_CONFIG_DIR": "", package.MARKER_ASKED: "1"}
    said = (0, "nokori %s\n" % version)
    runtime.expect("the program linked with a changed GMP", place.run(env, [program, "--version"]), said + (package.MARKER + "\n",))
    runtime.expect("the shipped program", place.run(env, [shipped, "--version"]), said + ("",))
    # The two runs above, by name.
    named = list(runtime.RELINKED)
    for which, path in (("shipped", os.path.join(out, "nokori.map")), ("relinked", os.path.join(out, "relinked/nokori.map"))):
        with open(path, encoding="utf-8", errors="replace") as f:
            members = set(re.findall(r"libHSghc-bignum-[^/ ]*\.a\(([^)]+)\)", f.read()))
        require(members and members <= build.BIGNUM_OWN, "the %s program has another GMP from GHC's own library" % which)
    require(not binary.read_program(program).deferred, "the relinked program lacks code that it needs")
    return named


def suite_and_relinked(target, version, scratch, tree, out, checkout):
    """Every test of the repository against the packages of the lock, on this platform; and the relinked program."""
    base = os.path.join(scratch, "full")
    os.makedirs(base)
    suite = os.path.join(base, "nokori-test")
    shutil.copy(os.path.join(out, "nokori-test"), suite)
    name, image = runtime.places(target)[0]
    with runtime.Place(name, image, scratch, checkout, runtime.LOOPBACK) as place:
        relinked = check_relinked(out, os.path.join(tree, verify.PROGRAM), place, scratch, version)
        names = runtime.check_suite(place, base, tree, suite, checkout, None)
    return names, relinked


def check(a, evidence):
    target, version = host_target(), a.tag[1:]
    file = os.path.abspath(a.archive)
    require(os.path.basename(file) == package.asset_name(a.tag, target), "%s is not the archive for %s" % (os.path.basename(file), target))
    checkout, out = os.path.abspath(a.source), os.path.join(os.path.abspath(a.build), "out")
    package.check_source(checkout, a.source_sha)
    before = sha256_file(file)
    # Not below the directory of a user or a build: the paths of a test are in what it prints.
    scratch = os.path.realpath(tempfile.mkdtemp(prefix="nokori-check-", dir=os.environ.get("RUNNER_TEMP")))
    try:
        tree = os.path.join(scratch, "unpacked")
        archive.unpack(file, tree)
        fetched = os.path.join(os.path.abspath(a.downloads), package.NOTICES)
        sources.fetch_all(fetched)
        expected = verify.Notices(tree, target, version, checkout, fetched)
        static = lambda t: verify.check_tree(t, target, version, a.state, a.source_sha, a.tooling_sha, checkout, expected)
        info, notices = static(tree)
        planted = controls.run_controls(tree, scratch, target, static, expected)
        write_text(os.path.join(evidence, "controls.txt"), "".join("refused as it should be: %s\n" % n for n in planted))
        runtime.fetch_images(target, os.path.join(evidence, "images.jsonl"))
        ran = runtime.check_all(tree, target, version, scratch, os.path.join(out, "nokori-test"), checkout)
        names, relinked = suite_and_relinked(target, version, scratch, tree, out, checkout)
        write_text(os.path.join(evidence, "tests.txt"), "\n".join(names) + "\n")
        static(tree)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    package.check_source(checkout, a.source_sha)
    require(sha256_file(file) == before, "the archive changed while it was checked")
    receipt = {"product": PRODUCT, "archive": os.path.basename(file), "sha256": before, "target": target, "tag": a.tag, "state": a.state,
               "source_sha": a.source_sha, "tooling_sha": a.tooling_sha, "run": json.loads(a.run), "programs": info["sha256"], "tools": info["tools"],
               "checks": {"controls": planted, "notices": collect.digest_of(notices), "notice checks": list(collect.NOTICE_CHECKS), "suite": names, "relinked": relinked, "runtime": ran}}
    # What collect.py will ask of it.
    collect.check_receipt(receipt, target, {k: receipt[k] for k in ("tag", "state", "source_sha", "tooling_sha", "run")})
    return receipt


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("archive", "source", "source-sha", "tooling-sha", "tag", "build", "downloads", "evidence", "run"):
        ap.add_argument("--" + name, required=True)
    ap.add_argument("--state", choices=("candidate", "tagged"), required=True)
    a = ap.parse_args()
    evidence = os.path.abspath(a.evidence)
    os.makedirs(evidence, exist_ok=True)
    started = time.time()
    try:
        receipt = check(a, evidence)
        for name in ("acquisitions.jsonl", "build.log", "build-info.json", "observed-nokori.tsv", "observed-objects.tsv", "observed-launcher.tsv", "plan.json"):
            if name != "acquisitions.jsonl" or os.path.exists(os.path.join(a.build, "out", name)):
                shutil.copy(os.path.join(a.build, "out", name), evidence)
        if receipt["target"].startswith("linux-"):
            shutil.copy(os.path.join(a.build, "out", "launcher-objects.tsv"), evidence)
        write_json(a.archive + ".receipt.json", receipt)
        checks = receipt["checks"]
        print("%s  %s" % (receipt["sha256"], receipt["archive"]))
        print("refused %d planted faults; %d tests of the whole suite; relinked: %s" % (len(checks["controls"]), len(checks["suite"]), ", ".join(checks["relinked"])))
        for place, ran in checks["runtime"].items():
            print("%s: %s" % (place, ", ".join("%d %s" % (len(v), k) for k, v in ran.items()) if isinstance(ran, dict) else "%d checks" % len(ran)))
        print("checked in %d s" % (time.time() - started))
    except Refused as e:
        write_text(os.path.join(evidence, "failure.txt"), "%s\n" % e)
        sys.exit("check: %s" % e)


if __name__ == "__main__":
    main()
