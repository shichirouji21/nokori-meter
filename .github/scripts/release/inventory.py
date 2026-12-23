"""Whose code is inside a portable archive, and the licences and sources that go with it.

Three questions, each answered from a different observation:
  what was linked      the linker's map: every object has a known owner, or the build ends
  what it came from    cabal's plan: every package the program depends on, since GHC copies code of one package
                       into another without a trace in the map
  what was read        WORKS below: code of other projects inside those packages, found by reading the sources
                       that packages.lock.tsv and pins.py name. REVIEWED says which ones were read.

README.md, "Whose code is inside", says what this shows and where it ends."""

import collections
import io
import os
import re
import tarfile

import lock
import pins
from common import PRODUCT, require, sha256_bytes, sha256_file

HERE = os.path.dirname(os.path.abspath(__file__))
TEXTS = os.path.join(HERE, "licences")

Component = collections.namedtuple("Component", "name version licence origin place")

# The lock whose packages were read for the works of others. Another lock has to be read again.
REVIEWED = "4d01073163e56211bb61222a7a9533069f279494a0bd1fa51cce452dafd73091"

# Code of other projects inside what is linked: name, version, licence, where it is, its text in licences/, targets.
WORKS = (
    ("xxHash", "0.8.3", "BSD-2-Clause", "the hash function of GHC's runtime system (rts/xxhash.h) and of the package hashable", "xxhash-0.8.3.txt", "all"),
    ("unicode-character-database", "15.1.0 and 15.0.0", "Unicode-3.0", "tables in GHC's library ghc-internal and in the package unicode-data", "unicode-3.0.txt", "all"),
    ("unicode-data-ghc", "ghc-9.10.3", "BSD-3-Clause", "the modules around those tables in ghc-internal", "unicode-data-ghc.txt", "all"),
    ("md5-plumb", "1993", "public domain", "the MD5 code in ghc-internal (cbits/md5.c), by Colin Plumb", "md5.txt", "all"),
    ("singletons", "in ghc-9.10.3", "BSD-3-Clause", "class declarations in ghc-internal, copied from the package singletons", "singletons.txt", "all"),
    ("lens", "in containers-0.7", "BSD-2-Clause", "alterF of Data.IntMap in GHC's library containers, from the package lens", "lens.txt", "all"),
    ("llvm-elf-relocations", "in ghc-9.10.3", "NCSA", "the numbers of ELF relocations in GHC's runtime system", "llvm-elf-relocations.txt", "linux"),
    ("bsd-execvp", "in ghc-9.10.3", "BSD-4-Clause-UC", "a derivative of BSD's execvp in GHC's library unix (cbits/execvpe.c); the University of California withdrew the advertising clause in 1999", "bsd-execvp.txt", "all"),
    ("cc0", "1.0", "CC0-1.0", "the text that Argon2, BLAKE2 and PBKDF2 in the package crypton refer to", "cc0-1.0.txt", "all"),
    ("libffi", "3.4.6", "MIT", "the foreign function library that GHC's Linux distributions link into the runtime system", "libffi-3.4.6.txt", "linux"),
    ("dlmalloc", "in libffi-3.4.6", "public domain", "the memory allocator in libffi, by Doug Lea", "dlmalloc.txt", "linux"),
    ("musl", pins.ALPINE_REVIEWED["musl"], "MIT", "the C library, as Alpine builds it", "musl-1.2.5.txt", "linux"),
)

COPYLEFT = "LGPL-3.0-or-later or GPL-2.0-or-later"

# Templates that the generators happy and alex copy into the parser of the package toml-parser.
GENERATORS = ("happy", "happy-lib", "alex")

# What the macOS linker may take from the system: these stubs of the SDK, and nothing else.
MACOS_STUBS = re.compile(r"/SDKs/MacOSX[0-9.]*\.sdk/(usr/lib/(lib(m|dl|c|z|iconv|ffi|pthread|charset|charset\.1|System|System\.B)|system/lib[A-Za-z0-9_]+)"
                         r"|System/Library/Frameworks/Security\.framework/(Versions/A/)?Security)\.tbd$")


# ------------------------------------------------------------------ what was linked

def linked_files(text, macos):
    """The object files and archives in a linker's map, archives without their members."""
    if macos:
        require("# Object files:" in text and "# Sections:" in text, "this is not a map of Apple's linker")
        section = text.split("# Object files:", 1)[1].split("# Sections:", 1)[0]
        files = {m.group(1) for m in re.finditer(r"^\[ *\d+\] (.+)$", section, re.M)} - {"linker synthesized"}
    else:
        require("Linker script and memory map" in text, "this is not a map of GNU ld")
        files = {m.group(1) for m in re.finditer(r"^LOAD (\S+)$", text, re.M)}
        # Of an archive that was merely offered, no member is in the list of what was taken.
        taken = {m.group(1) for m in re.finditer(r"^(/\S+\.a)\(\S+\)", text, re.M)}
        files = {f for f in files if not f.endswith(".a") or f in taken}
    files = {re.sub(r"\([^()]*\)$", "", f) for f in files}
    require(files, "the map names no file")
    return files


def owner(file, macos, work, units):
    """Who a linked file belongs to: ("hackage"|"ghc"|"gmp"|"libffi"|"musl"|"gcc"|"system"|"own", name-version)."""
    inside = file[len(work) + 1:] if file.startswith(work + "/") else None
    if inside:
        found = re.match(r"cabal/store/[^/]+/([^/]+)/lib/libHS[^/]+\.a$", inside)
        if found and found.group(1) in units:
            return "hackage", units[found.group(1)]
        found = re.match(r"ghc/lib/.*/libHS([A-Za-z][A-Za-z0-9-]*?)-(\d+(?:\.\d+)*)[^/]*\.a$", inside)
        if found:
            return "ghc", "%s-%s" % found.groups()
        if re.match(r"ghc/lib/.*/libCffi[^/]*\.a$", inside):
            return "libffi", "libffi"
        if inside == "gmp/lib/libgmp.a":
            return "gmp", "gmp-" + pins.GMP_VERSION
        if re.match(r"(dist-[a-z]+|tmp)/", inside):
            return "own", PRODUCT
    elif macos and MACOS_STUBS.search(file):
        return "system", os.path.basename(file)
    elif not macos and re.match(r"/tmp/cc\w+\.o$", file):
        return "own", PRODUCT
    elif not macos and re.match(r"/usr/lib/gcc/[^/]+/%s/(\.\./)*(\.\./lib/)?(lib(c|m|dl|pthread|rt|util|ssp_nonshared)\.a|r?crt[1in]\.o)$" % re.escape(pins.ALPINE_REVIEWED["gcc"]), file) \
            or not macos and re.match(r"/usr/lib/(lib(c|m|dl|pthread|rt|util|ssp_nonshared)\.a|r?crt[1in]\.o)$", file):
        return "musl", "musl"
    elif not macos and re.match(r"/usr/lib/gcc/[^/]+/%s/(libgcc(_eh)?\.a|crt(begin|end)[TS]?\.o)$" % re.escape(pins.ALPINE_REVIEWED["gcc"]), file):
        return "gcc", "gcc"
    require(False, "nothing owns the linked file %s" % file)


def observe(map_text, macos, work, plan):
    """The owners of everything in the map: {(kind, name)}."""
    units = {u["id"]: "%s-%s" % (u["pkg-name"], u["pkg-version"]) for u in plan["install-plan"]}
    return {owner(f, macos, work, units) for f in linked_files(map_text, macos)}


def check_launcher(observed, target):
    """The launcher is its own source and the C library, and nothing else."""
    kinds = {k for k, _n in observed}
    wanted = {"own", "system"} if target.startswith("macos-") else {"own", "musl", "gcc"}
    require(kinds == wanted, "the launcher is linked from: %s" % ", ".join(sorted(kinds)))


def check_observed(observed, target, hackage, ghc):
    """Refuses a link that has something outside the inventory, or lacks what must be there."""
    known = {"hackage": set(hackage), "ghc": set(ghc)}
    strange = sorted(n for k, n in observed if k in known and n not in known[k])
    require(not strange, "linked, but not a dependency of the program in the plan: %s" % ", ".join(strange))
    kinds = {k for k, _n in observed}
    needed = {"hackage", "ghc", "gmp", "own"} | ({"system"} if target.startswith("macos-") else {"libffi", "musl", "gcc"})
    require(needed <= kinds, "the map shows nothing of: %s" % ", ".join(sorted(needed - kinds)))


# ------------------------------------------------------------------ what has to be there

def components(target, hackage, ghc):
    """Every component whose notice the archive of this target must have. Packages are name-version."""
    found = [Component(PRODUCT, None, "MIT", "this program", PRODUCT)]
    found.append(Component("gmp", pins.GMP_VERSION, COPYLEFT, "arithmetic on large numbers, linked statically; see RELINKING.md", "gmp"))
    found.append(Component("mozilla-ca-certificates", pins.CA_DATE, "MPL-2.0", "share/nokori-meter/ca-bundle.crt, unchanged from %s" % pins.CA_URLS[0], "mozilla-ca-certificates"))
    split = lambda p: p.rsplit("-", 1)
    found += [Component(*split(p), None, "a Haskell package from Hackage", "haskell/" + p) for p in hackage]
    found += [Component(*split(p), None, "a library that comes with GHC " + pins.GHC_VERSION, "ghc/" + p) for p in ghc]
    system = target.split("-")[0]
    found += [Component(n, v, licence, where, "works/" + n) for n, v, licence, where, _text, on in WORKS if on in ("all", system)]
    if system == "linux":
        found.append(Component("gcc-runtime", pins.ALPINE_REVIEWED["gcc"], "GPL-3.0-or-later WITH GCC-exception-3.1", "the C compiler's runtime library", "works/gcc-runtime"))
    return found


# ------------------------------------------------------------------ texts and sources

def licence_of(archive):
    """The licence that a Haskell source archive declares, and its licence files: (identifier, {name: bytes})."""
    texts, declared = {}, None
    with tarfile.open(archive) as t:
        for m in t:
            parts = m.name.split("/")
            if len(parts) == 2 and m.isfile():
                data = t.extractfile(m).read()
                if parts[1].endswith(".cabal"):
                    named = re.search(r"^license:\s*(\S.*)$", data.decode("utf-8", "replace"), re.M | re.I)
                    declared = named and named.group(1).strip()
                if re.match(r"(licen[cs]e|copying|notice)", parts[1], re.I):
                    texts[parts[1]] = data
    return declared, texts


COMMENT = re.compile(r"/\*.*?\*/|\{-.*?-\}|(?:^[ \t]*(?://|--|#)[^\n]*\n)+", re.S | re.M)
HOLDER = re.compile(r"copyright|\(c\) *\d{4}|public domain|creative ?commons|\bCC0\b", re.I)


def notices_in_source(archive):
    """The comments of a source archive that name a holder or a dedication, each once, with the files they are in."""
    found = collections.OrderedDict()
    with tarfile.open(archive) as t:
        for m in sorted(t.getmembers(), key=lambda m: m.name):
            if not m.isfile() or not re.search(r"\.(hs|hsc|lhs|x|y|c|h|S|inc|table)$", m.name):
                continue
            text = t.extractfile(m).read().decode("utf-8", "replace")
            for c in COMMENT.finditer(text):
                if HOLDER.search(c.group(0)):
                    found.setdefault(c.group(0).strip("\n"), []).append(m.name.split("/", 1)[1])
    out = io.StringIO()
    for comment, files in found.items():
        out.write("%s\n%s\n\n" % ("\n".join("== " + f for f in files), comment))
    return out.getvalue()


def licence_files(target, version, sources, ghc_text, own_licence, notice, relinking):
    """Everything in licenses/ but the sources and BUILD-INFO.json, as {path: bytes}. It follows from verified inputs
    alone: package.py writes these files, and verify.py makes them again and compares.

    `sources` has GMP's archive and packages/; `ghc_text` gives the licence text of one of GHC's libraries."""
    files, listed = {}, []
    tracked = lambda name: open(os.path.join(TEXTS, name), "rb").read()
    works = {n: text for n, _v, _l, _w, text, _on in WORKS}
    hackage = ["%s-%s" % (p.name, p.version) for p in lock.read_lock() if p.use == "program"]
    with tarfile.open(os.path.join(sources, pins.GMP_SOURCE)) as t:
        for name in ("COPYING", "COPYING.LESSERv3", "COPYINGv2", "COPYINGv3", "README", "AUTHORS"):
            files["gmp/" + name] = t.extractfile("gmp-%s/%s" % (pins.GMP_VERSION, name)).read()
    for c in components(target, hackage, pins.GHC_LIBRARIES):
        licence = c.licence
        if c.name == PRODUCT:
            files[c.place + "/LICENSE"] = own_licence
        elif c.place == "mozilla-ca-certificates":
            files[c.place + "/LICENSE"] = tracked("mpl-2.0.txt")
        elif c.place.startswith("haskell/"):
            archive = os.path.join(sources, "packages", "%s-%s.tar.gz" % (c.name, c.version))
            licence, texts = licence_of(archive)
            require(licence and texts, "%s-%s has no licence text" % (c.name, c.version))
            files.update(("%s/%s" % (c.place, name), data) for name, data in texts.items())
            found = notices_in_source(archive)
            if found:
                files[c.place + "/NOTICES-IN-SOURCE.txt"] = found.encode("utf-8")
        elif c.place.startswith("ghc/"):
            library = "%s-%s" % (c.name, c.version)
            data = ghc_text(library)
            require(sha256_bytes(data) == pins.GHC_LIBRARIES[library], "the licence text of GHC's library %s is another one" % library)
            files[c.place + "/LICENSE"], licence = data, "BSD-3-Clause"
        elif c.name == "gcc-runtime":
            files[c.place + "/COPYING.RUNTIME"], files[c.place + "/COPYING3"] = tracked("gcc-runtime-exception-3.1.txt"), files["gmp/COPYINGv3"]
        elif c.place != "gmp":
            files[c.place + "/LICENSE"] = tracked(works[c.name])
        listed.append(c._replace(licence=licence))
    # The generators' templates are in the parser of toml-parser. happy-lib is happy's own library, without a licence file.
    for p in lock.read_lock():
        if p.name in GENERATORS:
            _licence, texts = licence_of(os.path.join(sources, "packages", "%s-%s.tar.gz" % (p.name, p.version)))
            require(texts or p.name == "happy-lib", "%s has no licence text" % p.name)
            files.update(("haskell/toml-parser-templates/%s-%s" % (name, p.name), data) for name, data in texts.items())
    listed.append(Component("happy-and-alex-templates", "as in the lock", "BSD-2-Clause and BSD-3-Clause", "parser code that happy and alex generate into the package toml-parser", "haskell/toml-parser-templates"))
    rows = ["component\tversion\tlicence\twhat it is\ttext"] + ["\t".join((c.name, c.version or version, c.licence, c.origin, "licenses/" + c.place)) for c in listed]
    files["COMPONENTS.tsv"] = ("\n".join(rows) + "\n").encode("utf-8")
    files["NOTICE.md"], files["RELINKING.md"] = notice.encode("utf-8"), relinking.encode("utf-8")
    empty = sorted(f for f, data in files.items() if len(data) < 60)
    require(not empty, "no text in %s" % ", ".join(empty))
    return files


def reviewed(lock_path):
    require(sha256_file(lock_path) == REVIEWED, "packages.lock.tsv is not the one whose packages were read for the works of others (REVIEWED in inventory.py)")


def observed_table(observed):
    return "".join("%s\t%s\n" % o for o in sorted(observed))

