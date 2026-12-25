"""Checks the source of a release before anything is built or verified with it.

  python3 preflight.py source CHECKOUT vX.Y.Z|"" [published]
                                checks versions, notes and documented commands and prints release_tag=vX.Y.Z; for a
                                source that is to be built also that its inputs were read for works of others.
                                With `published` it is one that was built and released before, maybe with other inputs
                                than these scripts know"""

import os
import re
import sys

import documented
import lock
import package
import scan
from common import PRODUCT, Refused, read_text, require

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


# Pages whose commands name the version of the release. What their text says about older ones is history and stays.
COMMANDS = ("docs/releasing.md", ".github/scripts/release/README.md")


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
    named = set(re.findall(r"nokori-meter-v?(\d+\.\d+\.\d+)", by_hand))
    require(named <= {version}, "the guide names other versions as well: %s" % ", ".join(sorted(named)))
    pinned = "\n".join(documented.commands(guide, documented.PINNED[1]))
    require(re.fullmatch(r"mise use -g github:%s@%s\n?" % (re.escape(documented.REPOSITORY), shown), pinned), "the guide's fixed version is another one: %s" % pinned)
    for name in COMMANDS:
        text = file(name)
        found = re.findall(r"\bv(\d+\.\d+\.\d+)", "\n".join(re.findall(r"^[ ]*```bash\n(.*?)^[ ]*```$", text, re.M | re.S))) + re.findall(r"refs/tags/v(\d+\.\d+\.\d+)", text)
        require(found and set(found) == {version}, "the commands in %s are for the version %s" % (name, ", ".join(sorted(set(found))) or "of nobody"))
    unpinned = "\n".join(documented.commands(readme, documented.UNPINNED[1]))
    require(re.fullmatch(r"mise use -g github:%s\n?" % re.escape(documented.REPOSITORY), unpinned), "the README's mise command is another one: %s" % unpinned)
    check_expectations(checkout, version)


# Every file that expects a version of the program, and how it writes it. A new place has to be added here: the check
# also looks for files that name a version of nokori and are not in this list.
EXPECTATIONS = {
    "test/Test/App.hs": r"nokori (\d+\.\d+\.\d+)\\n",
    "test/Test/Executable.hs": r"nokori (\d+\.\d+\.\d+)\\n",
    "test/Test/Claude.hs": r"nokori-meter/(\d+\.\d+\.\d+)",
    "test/Test/ClaudeAdmin.hs": r"nokori-meter/(\d+\.\d+\.\d+)",
    "test/Test/Codex.hs": r'\\"name\\":\\"nokori-meter\\",\\"version\\":\\"(\d+\.\d+\.\d+)\\"',
    "test/Test/Stub.hs": r'\\"name\\":\\"nokori-meter\\",\\"version\\":\\"(\d+\.\d+\.\d+)\\"',
}
ANY_VERSION = re.compile(r'nokori(?:-meter)?(?:\\?["\s,:/@v-]|version){1,12}(\d+\.\d+\.\d+)')


def check_expectations(checkout, version):
    """What the program will say of itself, before anything is built: the tests expect this version, the source has
    none of its own, and Nix takes it from the Cabal file."""
    for name, form in EXPECTATIONS.items():
        found = re.findall(form, read_text(os.path.join(checkout, name)))
        require(found and set(found) == {version}, "%s expects the version %s" % (name, ", ".join(sorted(set(found))) or "in another form"))
    for top in ("src", "app", "test", "nix"):
        for directory, _below, files in os.walk(os.path.join(checkout, top)):
            for file in files:
                path = os.path.join(directory, file)
                name = os.path.relpath(path, checkout)
                if file.endswith((".hs", ".nix")) and name not in EXPECTATIONS:
                    found = ANY_VERSION.findall(read_text(path))
                    require(not found, "%s names the version %s and is not known to" % (name, ", ".join(found)))
    nix = read_text(os.path.join(checkout, "nix/package.nix"))
    require('cabalFile = builtins.readFile ../nokori-meter.cabal;' in nix and 'version = builtins.head (builtins.match ".*\\nversion:[ ]*([0-9.]+)\\n.*" cabalFile);' in nix
            and re.search(r"^ *inherit version src;$", nix, re.M), "nix/package.nix does not take the version from the Cabal file")
    require(re.findall(r"\nversion:[ ]*([0-9.]+)\n", read_text(os.path.join(checkout, PRODUCT + ".cabal"))) == [version], "Nix would read another version from the Cabal file")
    require("versionText = T.pack (showVersion Paths.version)" in read_text(os.path.join(checkout, "src/Nokori/Version.hs")), "the program does not take its version from the Cabal file")


def check_source(checkout, tag, building=True):
    version = package.declared_version(checkout)
    require(not tag or tag == "v" + version, "the source declares %s, the tag is %s" % (version, tag))
    require(package.asset_name("v" + version, "linux-x64") == "%s-v%s-linux-x64.tar.gz" % (PRODUCT, version), "the archives have other names")
    check_versions(checkout, version)
    if building:
        lock.read_lock()
        scan.check_recorded(checkout)
        package.relinking()
    return "v" + version


def main():
    try:
        given = sys.argv[1:]
        if len(given) not in (3, 4) or given[0] != "source" or given[3:] not in ([], ["published"]):
            sys.exit(__doc__)
        print("release_tag=" + check_source(given[1], given[2], building=len(given) == 3))
    except Refused as e:
        sys.exit("preflight: %s" % e)


if __name__ == "__main__":
    main()
