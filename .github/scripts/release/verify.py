"""Checks an unpacked archive against what this repository says it must hold. Nothing of it is run here.

What is expected comes from the lock, pins.py, inventory.py and the source checkout, never from the archive."""

import json
import os
import re
import stat
import tempfile

import binary
import inventory
import lock
import package
import pins
from common import COMMAND, PRODUCT, Refused, read_text, require, run, sha256_file

PROGRAM = "libexec/nokori-meter/nokori"
LAUNCHER = "bin/nokori"
BUNDLE = "share/nokori-meter/ca-bundle.crt"
SYSTEM = {
    PROGRAM: {"/usr/lib/libSystem.B.dylib", "/usr/lib/libiconv.2.dylib", "/usr/lib/libcharset.1.dylib", "/usr/lib/libffi.dylib",
              "/System/Library/Frameworks/Security.framework/Versions/A/Security"},
    LAUNCHER: {"/usr/lib/libSystem.B.dylib"},
}
# Places of a build machine or a package manager that no executable may name.
FOREIGN = re.compile(rb"/nix/store/|/opt/homebrew|/usr/local/(?:Cellar|opt|lib)/|/Users/|/home/(?!buildozer/aports/)|/opt/hostedtoolcache|/runner/")


def entries(tree):
    found = {}
    for directory, below, files in os.walk(tree):
        for name in below + files:
            path = os.path.join(directory, name)
            mode = os.lstat(path).st_mode
            require(stat.S_ISREG(mode) or stat.S_ISDIR(mode), "%s is neither a file nor a directory" % os.path.relpath(path, tree))
            if stat.S_ISREG(mode):
                found[os.path.relpath(path, tree)] = stat.S_IMODE(mode)
    return found


def check_layout(tree, components):
    """The files outside the licence texts are exactly the expected ones; every component has a text."""
    found = entries(tree)
    packages = lock.read_lock()
    expected = {LAUNCHER: 0o755, PROGRAM: 0o755, BUNDLE: 0o644}
    fixed = ["NOTICE.md", "COMPONENTS.tsv", "BUILD-INFO.json", "RELINKING.md"]
    fixed += ["sources/" + n for n in (pins.GMP_SOURCE, "nokori-meter-source.tar.gz", "release-scripts.tar.gz")]
    fixed += ["sources/packages/%s-%s.%s" % (p.name, p.version, end) for p in packages for end in ("tar.gz", "cabal")]
    expected.update({"licenses/" + n: 0o644 for n in fixed})
    places = {"licenses/" + c.place for c in components} | {"licenses/haskell/toml-parser-templates"}
    texts = {f: m for f, m in found.items() if os.path.dirname(f) in places}
    missing = sorted(set(expected) - set(found))
    require(not missing, "missing from the archive: %s" % ", ".join(missing[:5]))
    extra = sorted(set(found) - set(expected) - set(texts))
    require(not extra, "not expected in the archive: %s" % ", ".join(extra[:5]))
    modes = sorted(f for f, m in found.items() if m != expected.get(f, 0o644))
    require(not modes, "wrong permissions: %s" % ", ".join(modes[:5]))
    for place in sorted(places):
        named = [f for f in texts if os.path.dirname(f) == place and os.path.basename(f) != "NOTICES-IN-SOURCE.txt"]
        require(named and all(os.path.getsize(os.path.join(tree, f)) > 60 for f in named), "no licence text for %s" % place[len("licenses/"):])


def check_program(tree, place, target):
    system, cpu = target.split("-")
    path = os.path.join(tree, place)
    p = binary.read_program(path)
    require((p.system, p.cpu) == (system, cpu), "%s is for %s-%s, not %s" % (place, p.system, p.cpu, target))
    if system == "linux":
        require(p.static, "%s needs a loader or shared libraries" % place)
    else:
        require(p.minimum == pins.MACOS_MINIMUM, "%s is built for macOS %s, not %s" % (place, p.minimum, pins.MACOS_MINIMUM))
        require(not p.search, "%s has library search paths: %s" % (place, ", ".join(p.search)))
        require(not p.deferred, "%s lacks code that it needs, which would show only in use: %s" % (place, ", ".join(p.deferred[:3])))
        require(set(p.needs) <= SYSTEM[place], "%s needs a library that macOS does not have: %s" % (place, ", ".join(sorted(set(p.needs) - SYSTEM[place]))))
    with open(path, "rb") as f:
        named = FOREIGN.search(f.read())
    require(not named, "%s names a place of a build machine: %s" % (place, named and named.group(0).decode()))


def check_licences(tree, components, version, checkout):
    base = os.path.join(tree, "licenses")
    rows = [l.split("\t") for l in read_text(os.path.join(base, "COMPONENTS.tsv")).splitlines()[1:]]
    require(all(len(r) == 5 and all(r) for r in rows), "COMPONENTS.tsv is not a full table")
    listed = {(r[0], r[1], r[4]) for r in rows}
    expected = {(c.name, c.version or version, "licenses/" + c.place) for c in components} | {("happy-and-alex-templates", "as in the lock", "licenses/haskell/toml-parser-templates")}
    require(len(rows) == len(listed), "COMPONENTS.tsv names a component twice")
    require(listed == expected, "COMPONENTS.tsv is not the inventory: %s" % ", ".join(sorted("%s %s" % r[:2] for r in listed ^ expected)[:5]))
    for name, _version, _licence, _where, text, _on in inventory.WORKS:
        place = os.path.join(base, "works", name, "LICENSE")
        if os.path.exists(place):
            require(sha256_file(place) == sha256_file(os.path.join(inventory.TEXTS, text)), "the licence text of %s is another one" % name)
    require(read_text(os.path.join(base, PRODUCT, "LICENSE")) == read_text(os.path.join(checkout, "LICENSE")), "the licence of nokori is another one")
    require(read_text(os.path.join(base, "RELINKING.md")) == package.relinking(), "RELINKING.md is another one")


def check_sources(tree, checkout, source_sha, version):
    sources = os.path.join(tree, "licenses/sources")
    require(sha256_file(os.path.join(sources, pins.GMP_SOURCE)) == pins.GMP_SHA256, "the source of GMP is not the pinned one")
    for p in lock.read_lock():
        for end, sha256 in (("tar.gz", p.source), ("cabal", p.metadata)):
            name = "%s-%s.%s" % (p.name, p.version, end)
            require(sha256_file(os.path.join(sources, "packages", name)) == sha256, "the source %s is not the locked one" % name)
    with tempfile.TemporaryDirectory() as d:
        again = os.path.join(d, "source.tar.gz")
        package.export(checkout, source_sha, "%s-%s" % (PRODUCT, version), again)
        require(sha256_file(again) == sha256_file(os.path.join(sources, "nokori-meter-source.tar.gz")), "the source of nokori is not that of %s" % source_sha)


def check_trust(tree):
    path = os.path.join(tree, BUNDLE)
    require(sha256_file(path) == pins.CA_SHA256, "the certificates are not the pinned ones")
    number = read_text(path).count("-----BEGIN CERTIFICATE-----")
    require(number == pins.CA_CERTIFICATES, "%d certificates, %d expected" % (number, pins.CA_CERTIFICATES))


def check_info(tree, target, version, state, source_sha, tooling_sha):
    info = json.loads(read_text(os.path.join(tree, "licenses/BUILD-INFO.json")))
    expected = {"product": PRODUCT, "command": COMMAND, "version": version, "target": target, "state": state, "tag": "v" + version if state == "tagged" else None,
                "source_sha": source_sha, "tooling_sha": tooling_sha}
    wrong = sorted(k for k, v in expected.items() if info.get(k) != v)
    require(not wrong, "BUILD-INFO.json is about another build: %s" % ", ".join("%s is %r" % (k, info.get(k)) for k in wrong))
    for place in (LAUNCHER, PROGRAM, BUNDLE):
        require(info["sha256"].get(place) == sha256_file(os.path.join(tree, place)), "%s is not the file that was built" % place)
    return info


def check_signatures(tree, target):
    """macOS on Apple silicon ends a program whose signature does not fit it. Only macOS can check one."""
    if target.startswith("macos-"):
        for place in (LAUNCHER, PROGRAM):
            try:
                run(["/usr/bin/codesign", "--verify", "--strict", os.path.join(tree, place)])
            except Refused:
                raise Refused("the signature of %s does not fit it" % place)


def check_tree(tree, target, version, state, source_sha, tooling_sha, checkout):
    """Every check of the files, in an order in which each fault shows as itself."""
    hackage = ["%s-%s" % (p.name, p.version) for p in lock.read_lock() if p.use == "program"]
    components = inventory.components(target, hackage, pins.GHC_LIBRARIES)
    check_layout(tree, components)
    for place in (LAUNCHER, PROGRAM):
        check_program(tree, place, target)
    check_trust(tree)
    check_licences(tree, components, version, checkout)
    check_sources(tree, checkout, source_sha, version)
    info = check_info(tree, target, version, state, source_sha, tooling_sha)
    check_signatures(tree, target)
    return info
