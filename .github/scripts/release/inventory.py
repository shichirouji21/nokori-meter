"""Whose code is inside a portable archive, and the licences and sources that go with it.

Three questions, each answered from a different observation:
  what was linked      the linker's map: every object has a known owner, or the build ends
  what it came from    cabal's plan: every package the program depends on, since GHC copies code of one package
                       into another without a trace in the map
  what was read        mapping.py: code of other projects inside those packages, found by reading the sources that
                       scan.py goes through

`licence_files` writes the notices from the pinned upstream sources. notices.py decides whether they are right: it reads
the same sources with code of its own, and nothing here is used for that.

README.md, "Whose code is inside", says what this shows and where it ends."""

import collections
import gzip
import io
import lzma
import os
import re
import tarfile

import lock
import mapping
import pins
from common import PRODUCT, require

Component = collections.namedtuple("Component", "name version licence origin place remark")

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
        if not macos and re.fullmatch(r"ghc/lib/.*/libCffi(?:_thr)?\.a", inside):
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


def units_of(plan):
    """What cabal's plan says of each unit: {id: name-version}. The id is also the name of the unit's directory."""
    return {u["id"]: "%s-%s" % (u["pkg-name"], u["pkg-version"]) for u in plan["install-plan"]}


def observe(map_text, macos, work, plan):
    """The owners of everything in the map: {(kind, name)}."""
    units = units_of(plan)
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


def linked_objects(map_text, macos, work, plan):
    """{(component, object)} of everything that the linker took from a library. Whose an object is comes from its library's
    owner and not from the name of the file, because for macOS cabal shortens that name (libHScryptn-1.0.6-006e2e60.a)."""
    if macos:
        members = re.findall(r"^\[ *\d+\] (\S.*?\.a)(?:\[\d+\])?\(([^()]*)\)$", map_text, re.M)
    else:
        # The section before the memory map says which members were taken, and for whom.
        members = re.findall(r"^(/\S+\.a)\((\S+)\)", map_text, re.M)
    require(members, "the map names no member of an archive")
    units = units_of(plan)
    owners = {library: re.sub(r"-\d+(\.\d+)*$", "", owner(library, macos, work, units)[1]) for library in {m[0] for m in members}}
    return {(owners[library], member) for library, member in members}


def absent_objects(map_text, macos, work, plan):
    """The works of mapping.ABSENT that the linker did take: {name}. GNU's linker says for which symbol it took an object, and
    Apple's lists the symbols of each, so a module is seen by its name even where its object's is not enough."""
    taken = linked_objects(map_text, macos, work, plan)
    here = {name: a for name, a in mapping.ABSENT.items() if a.on in ("all", "macos" if macos else "linux")}
    if any(a.symbols for a in here.values()):
        require(re.search(r"\w+zi\w+_(info|closure)\b", map_text), "the map names no symbol of a Haskell module, so it does not say which are there")
    return {name for name, a in here.items() if a.objects and any(whose == a.component and re.fullmatch(a.objects, member) for whose, member in taken) or a.symbols and re.search(a.symbols, map_text)}


def objects_table(map_text, macos, work, plan):
    """The objects that the linker took from libraries, as evidence of what is in the program. That an object was taken does
    not show that its code stayed: Apple's linker strips what nothing calls, and GNU's can. Both say what they kept, by its
    symbols or by the sections that have a place. An object of which nothing stayed is marked. When a map for Linux cannot
    be read that far, each is marked as unknown: this is evidence and ends no build."""
    taken = linked_objects(map_text, macos, work, plan)
    if macos:
        numbers = set(re.findall(r"^0x\S+[ \t]+0x\S+[ \t]+\[ *(\d+)\] ", map_text.partition("# Symbols:")[2].partition("# Dead Stripped Symbols:")[0], re.M))
        require(numbers, "the map names no symbol")
        lines = [m.group(0) for m in re.finditer(r"^\[ *(\d+)\] .*$", map_text.partition("# Sections:")[0], re.M) if m.group(1) in numbers]
    else:
        placed = re.findall(r"^ \.(?:text|rodata|data|bss)\S*\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)\s+(/\S+\.a\(\S+\))$", map_text.partition("Linker script and memory map")[2], re.M)
        lines = [file for address, size, file in placed if int(address, 16) and int(size, 16)]
    stayed = linked_objects("\n".join(lines), macos, work, plan) if lines else None
    return "".join("%s\t%s\t%s\n" % (o + ("unknown" if stayed is None else "" if o in stayed else "stripped",)) for o in sorted(taken))


def native_objects(table, launcher):
    """Retain the members, even when stripped, for source reconciliation during collection."""
    owners = {"musl": [], "gcc": []}
    if not launcher:
        owners["libffi"] = []
    for line in table.splitlines():
        name, member, state = line.split("\t")
        if name in owners:
            require(state in ("", "stripped"), "unknown retention of %s in %s" % (member, name))
            owners[name].append(member)
        elif launcher:
            require(False, "unexpected launcher archive member " + member)
    return owners


def check_absent(map_text, macos, work, plan):
    found = sorted(absent_objects(map_text, macos, work, plan))
    require(not found, "linked, and its terms are in no archive: %s" % "; ".join("%s, %s" % (n, mapping.ABSENT[n].what) for n in found))


# ------------------------------------------------------------------ reading the sources

# Where GHC's source has its libraries, when not in libraries/NAME.
PLACES = {"rts": "rts", "containers": "libraries/containers/containers"}
COMMENT = re.compile(r"/\*.*?\*/|\{-.*?-\}|(?:^[ \t]*(?://|--|#|;|%)[^\n]*\n)+", re.S | re.M)
HOLDER = re.compile(r"copyright|\(c\)[ \t]*(\d{4}|[A-Z])|\u00a9|public[ \t\r\n*#/;-]+domain|creative[ \t]?commons|\bCC0\b", re.I)
FIELD = re.compile(r"^copyright[ \t]*:.*(?:\n[ \t]+\S.*)*", re.I | re.M)
MARK = "@@ "


class Upstream:
    """The files of the pinned sources, for writing. They were compared with their pins when they were fetched."""

    def __init__(self, fetched, packages, gmp):
        self.fetched, self.packages, self.gmp, self.held = fetched, packages, gmp, {}

    def archive(self, key):
        if key not in self.held:
            if key == "libffi":
                data = self.archive("ghc")["libffi-tarballs/libffi-3.4.6.tar.gz"]
            else:
                path = os.path.join(self.packages, key[len("hackage/"):] + ".tar.gz") if key.startswith("hackage/") else self.gmp if key == "gmp" else os.path.join(self.fetched, pins.NOTICE_SOURCES[key].file)
                with open(path, "rb") as f:
                    data = f.read()
            opened = lzma.decompress(data) if data[:6] == b"\xfd7zXZ\0" else gzip.decompress(data)
            with tarfile.open(fileobj=io.BytesIO(opened)) as t:
                # GHC's archive has most modules of containers as hard links, which are files as well.
                self.held[key] = {m.name.split("/", 1)[1]: t.extractfile(m).read() for m in t if m.isreg() or m.islnk()}
        return self.held[key]

    def text(self, address):
        key, path, lines = (address.split(":") + ["", ""])[:3]
        if path:
            data = self.archive(key)[path]
        else:
            with open(os.path.join(self.fetched, pins.NOTICE_SOURCES[key].file), "rb") as f:
                data = f.read()
        if lines:
            first, last = map(int, lines.split("-"))
            data = b"".join(data.splitlines(True)[first - 1:last])
        return data

    def component(self, name, version, ghc):
        """The files of a package or of one of GHC's libraries."""
        if not ghc:
            return self.archive("hackage/%s-%s" % (name, version))
        place = PLACES.get(name, "libraries/" + name) + "/"
        return {f[len(place):]: data for f, data in self.archive("ghc").items() if f.startswith(place)}


def licence_of(name, files, upstream):
    """The licence that a source declares, and its licence files: (identifier, {name: bytes})."""
    cabal = next(data for f, data in files.items() if re.fullmatch(r"[^/]+\.cabal(\.in)?", f)).decode("utf-8", "replace")
    declared = re.search(r"^license:\s*(\S.*?)\s*$", cabal, re.M | re.I).group(1)
    texts = {f: data for f, data in files.items() if "/" not in f and re.match(r"(licen[cs]e|copying|notice)", f, re.I)}
    if not texts:
        require(name in mapping.WITHOUT_TEXT, "%s has no licence text" % name)
        texts = {"LICENSE": upstream.text(mapping.WITHOUT_TEXT[name][0])}
    return declared, texts


def extracted(origin, name, path):
    """Every file is searched, whatever its type, but for the rules of mapping.py."""
    return not any(e.on in ("all", origin, name) and re.fullmatch(e.path, path) for e in mapping.EXCLUDED)


def notices_in_source(origin, name, files):
    """The comments of a source that name a holder or a dedication, each once, with the files they are in; and the lines that
    do so and stand in none of them."""
    found = collections.OrderedDict()
    for path in sorted(files):
        if not extracted(origin, name, path):
            continue
        text = files[path].decode("utf-8", "replace").replace("\r\n", "\n")
        said = [c.group(0) for c in (FIELD if ".cabal" in path else COMMENT).finditer(text) if HOLDER.search(c.group(0))]
        said += [line for line in text.split("\n") if HOLDER.search(line) and not any(line.strip() in c for c in said)]
        for comment in said:
            comment = comment.strip("\n")
            require(not re.search("(?m)^" + MARK, comment), "a comment in %s of %s has a line that begins like the name of a file" % (path, name))
            if comment.strip():
                paths = found.setdefault(comment, [])
                if path not in paths:
                    paths.append(path)
    return "".join("%s\n%s\n\n" % ("\n".join(MARK + f for f in paths), comment) for comment, paths in found.items())


# ------------------------------------------------------------------ what has to be there

def components(target, packages, libraries):
    """Every component whose notice the archive of this target must have; without a licence where the source declares it."""
    found = [Component(PRODUCT, None, "MIT", "this program", PRODUCT, "")]
    found.append(Component("gmp", pins.GMP_VERSION, mapping.GMP_LICENCE, "arithmetic on large numbers, linked statically; see RELINKING.md", "gmp", ""))
    found.append(Component("mozilla-ca-certificates", pins.CA_DATE, "MPL-2.0", "share/nokori-meter/ca-bundle.crt, unchanged from %s" % pins.CA_URLS[0], "mozilla-ca-certificates", mapping.CERTIFICATES_REMARK))
    remark = lambda name: mapping.READS.get(name, "")
    found += [Component(p.name, p.version, None, "a Haskell package from Hackage", "haskell/%s-%s" % (p.name, p.version), remark(p.name)) for p in packages if p.use == "program"]
    found += [Component(p.name, p.version, None, "a generator whose templates are in the parser of toml-parser", "haskell/%s-%s" % (p.name, p.version), remark(p.name)) for p in packages if p.name in mapping.GENERATORS]
    found += [Component(*l.rsplit("-", 1), None, "a library that comes with GHC " + pins.GHC_VERSION, "ghc/" + l, remark(l.rsplit("-", 1)[0])) for l in libraries]
    return found + [Component(w.name, w.version, w.licence, w.what, w.place or "works/" + w.name, w.remark) for w in mapping.WORKS if w.on in ("all", target.split("-")[0], target)]


# Include file-local attributions, origin markers, conversions and modifications.
MUSL_MARK = re.compile(
    rb"copyright|SPDX-License-Identifier|public domain|origin:|"
    rb"by (?:Rich Felker|Ian Lance Taylor|David Schultz|David Burren)|Poul-Henning Kamp|"
    rb"copied from kernel definition",
    re.I,
)


def musl_notices(files):
    # For both Linux archives, include shared inputs and both 64-bit ABIs.
    other = {p.split("/")[1] for p in files if p.startswith("arch/")} - {"generic", "aarch64", "x86_64"}
    out = []
    for path, data in sorted(files.items()):
        if not path.startswith(("src/", "crt/", "ldso/", "include/", "arch/", "compat/")):
            continue
        if other.intersection(path.split("/")[1:-1]):
            continue
        # A separate grant can occur after code, e.g. crypt_md5.c:155.
        blocks = [b for b in re.findall(rb"/\*.*?\*/", data, re.S) if MUSL_MARK.search(b)]
        if blocks:
            out.append(b"@@ " + path.encode("ascii") + b"\n" + b"\n".join(blocks) + b"\n\n")
    return b"".join(out)


def licence_files(target, version, upstream, own_licence, notice, relinking):
    """Everything in licenses/ but BUILD-INFO.json and the source archives, as {path: bytes}. It follows from the pinned
    sources alone: package.py writes these files, and verify.py has them made again and compares."""
    files, listed = {}, []
    works = {w.name: w for w in mapping.WORKS}
    for c in components(target, lock.read_lock(), pins.GHC_LIBRARIES):
        licence = c.licence
        if c.name == PRODUCT:
            files[c.place + "/LICENSE"] = own_licence
        elif c.place == "gmp":
            files.update(("gmp/" + f, upstream.archive("gmp")[f]) for f in mapping.GMP_TEXTS)
        elif c.place == "mozilla-ca-certificates":
            files[c.place + "/LICENSE"] = upstream.text(mapping.CERTIFICATES_TEXT)
        elif c.name in works and works[c.name].place:
            require(c.place + "/LICENSE" in files, "%s has no text of its own, and %s has none either" % (c.name, c.place))
        elif c.place.startswith("works/"):
            files.update(("%s/%s" % (c.place, f), upstream.text(address)) for f, address in works[c.name].texts.items())
            if c.name == "musl":
                files[c.place + "/NOTICES.txt"] = musl_notices(upstream.archive("musl"))
        else:
            ghc = c.place.startswith("ghc/")
            held = upstream.component(c.name, c.version, ghc)
            licence, texts = licence_of(c.name, held, upstream)
            files.update(("%s/%s" % (c.place, f), data) for f, data in texts.items())
            extract = notices_in_source("ghc" if ghc else "hackage", c.name, held)
            if extract:
                files[c.place + "/NOTICES-IN-SOURCE.txt"] = extract.encode("utf-8")
        listed.append(c._replace(licence=licence))
    files["sources/" + mapping.SUFFIX_LIST[0]] = upstream.text(mapping.SUFFIX_LIST[1])
    rows = ["component\tversion\tlicence\twhat it is\ttext\tremark"] + ["\t".join((c.name, c.version or version, c.licence, c.origin, "licenses/" + c.place, c.remark)) for c in listed]
    files["COMPONENTS.tsv"] = ("\n".join(rows) + "\n").encode("utf-8")
    files["NOTICE.md"], files["RELINKING.md"] = notice.encode("utf-8"), relinking.encode("utf-8")
    empty = sorted(f for f, data in files.items() if len(data) < 60 and not f.endswith("/NOTICES-IN-SOURCE.txt"))
    require(not empty, "no text in %s" % ", ".join(empty))
    return files


def observed_table(observed):
    return "".join("%s\t%s\n" % o for o in sorted(observed))

