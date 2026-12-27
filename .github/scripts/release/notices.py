"""Decides whether the notices of a finished archive are right, from the upstream sources themselves.

What is expected is read here from the pinned sources (sources.py), and never from the archive's own texts, from GHC's
binary distribution or from the code that wrote the notices (inventory.py): this module does not import that one, not
even through another, and a test keeps it so. What both read is data: the lock, the pins and mapping.py.

  licence texts   for a package or a library the files that its own Cabal file names, and those of mapping.py; for a work
                  the text at its address. A source that is missing or another one is a refusal, never a skipped check
  components      a row for each package, library, work and fixed part, with the licence that its own source declares
  extracts        every line of a source that names a holder stands in NOTICES-IN-SOURCE.txt under its file, or the file falls
                  under a rule of EXCLUDED in mapping.py; every extract stands in the file that it names, and this module
                  finds a holder there as well
  suffix list     the shipped source gives the table that is compiled into the program

`differences` returns everything that is wrong, not only the first thing."""

import collections
import os
import re

import lock
import mapping
import native
import pins
import scan
from common import PRODUCT, require

# What `check` and its callers look at, by name, for the receipt.
CHECKS = ("leads answered", "licence texts", "components", "extracts", "suffix list", "absent works", "required words", "made again")
# Made by the packaging, and looked at in other ways than byte for byte.
GENERATED = ("COMPONENTS.tsv", "NOTICE.md", "RELINKING.md", "BUILD-INFO.json")
EXTRACT = "NOTICES-IN-SOURCE.txt"
MARK = "@@ "
HEADER = "component\tversion\tlicence\twhat it is\ttext\tremark"

# A statement of a holder, or a dedication, in any file. It takes too much rather than too little ("the copyright holder" in
# the body of a licence, a list with an item (c)): when this reading is the narrower one, what the writer loses is not missed.
STATEMENT = re.compile(rb"(?i:copyright|public[ \t\r\n*#/;-]+domain|creative[ \t]?commons|\bCC0\b)|\([cC]\)[ \t]*[0-9A-Za-z]|\xc2\xa9"
                       rb"|(?<![\x80-\xff])\xa9[ \t]*(?:\d{4}\b|(?:by )?[A-Z][a-z]+ )")

# Words with which terms begin. Where a file has them, its extract has them too.
TERMS = re.compile(r"Redistribution and use in source and binary|Permission is hereby granted|Permission to use, copy,? modify|Redistributions? of source code must retain", re.I)

Expected = collections.namedtuple("Expected", "texts rows trees suffix_table absent")
Row = collections.namedtuple("Row", "component version licence place remark")


# ------------------------------------------------------------------ reading Cabal files

def fields(cabal):
    """{field: its words} of a package, up to its first section."""
    found, name = {}, None
    for line in cabal.splitlines():
        if re.match(r"\s*--", line) or not line.strip():
            continue
        if re.match(r"(?i)(library|executable|test-suite|benchmark|common|flag|source-repository|custom-setup)\b(?![ \t]*:)", line):
            break
        at = re.match(r"([A-Za-z-]+)[ \t]*:[ \t]*(.*)$", line)
        if at:
            name = at.group(1).lower()
            found[name] = at.group(2)
        elif name:
            found[name] += " " + line.strip()
    return {k: v.strip() for k, v in found.items()}


def described(files, name, version, what):
    """The declared licence and the named licence files of the Cabal file in a source, which has to be for this package.
    GHC writes the version into some of its own when it is built."""
    cabals = [f for f in files if re.fullmatch(re.escape(name) + r"\.cabal(\.in)?", f)]
    require(len(cabals) == 1, "%s has %d Cabal files" % (what, len(cabals)))
    held = fields(files[cabals[0]].decode("utf-8", "replace"))
    short = pins.GHC_VERSION.split(".")
    said = held.get("version", "").replace("@ProjectVersionMunged@", pins.GHC_VERSION).replace("@ProjectVersionForLib@", "%s.%s%02d" % (short[0], short[1], int(short[2])))
    require((held.get("name"), said) == (name, version), "%s is the source of %s %s" % (what, held.get("name"), said))
    licence = held.get("license")
    require(licence in mapping.ASKS, "%s declares the licence %s, and nobody has read what it asks (ASKS in mapping.py)" % (what, licence))
    named = [f for field in ("license-file", "license-files") for f in re.split(r"[,\s]+", held.get(field, "")) if f]
    return licence, named


# ------------------------------------------------------------------ what has to be there

def texts_of(sources, files, name, named, what):
    """{file: text} of a package or library: what its Cabal file names, what mapping.py adds, and nothing left over."""
    further = mapping.FURTHER_TEXTS.get(name, {})
    if not named:
        require(name in mapping.WITHOUT_TEXT, "%s has no licence file of its own, and mapping.py says of none that it applies" % what)
        return {"LICENSE": sources.text(mapping.WITHOUT_TEXT[name][0])}
    require(name not in mapping.WITHOUT_TEXT, "%s has a licence file of its own, and mapping.py names another" % what)
    missing = [f for f in list(named) + list(further) if f not in files]
    require(not missing, "%s has no file %s" % (what, ", ".join(missing)))
    like = {f for f in files if re.fullmatch(r"(?i)(licen[cs]e|copying|notice)[^/]*", f)}
    left = sorted(like - set(named) - set(further))
    require(not left, "%s has the file %s, which neither its Cabal file nor mapping.py names" % (what, ", ".join(left)))
    return {f: files[f] for f in list(named) + list(further)}


def expect(sources, target, version, own_licence, packages=None, libraries=None, works=None):
    """Reads everything that an archive for this target must have. Once for a run: the comparison is made many times."""
    packages = lock.read_lock() if packages is None else packages
    libraries = pins.GHC_LIBRARIES if libraries is None else libraries
    works = mapping.WORKS if works is None else works
    texts, rows, trees = {}, [], {}

    def add(place, held, row):
        texts.update(("%s/%s" % (place, f), data) for f, data in held.items())
        rows.append(row)
    add(PRODUCT, {"LICENSE": own_licence}, Row(PRODUCT, version, "MIT", PRODUCT, ""))
    gmp = sources.tree("gmp")
    add("gmp", {f: gmp[f] for f in mapping.GMP_TEXTS}, Row("gmp", pins.GMP_VERSION, mapping.GMP_LICENCE, "gmp", ""))
    add("mozilla-ca-certificates", {"LICENSE": sources.text(mapping.CERTIFICATES_TEXT)}, Row("mozilla-ca-certificates", pins.CA_DATE, "MPL-2.0", "mozilla-ca-certificates", mapping.CERTIFICATES_REMARK))
    for p in scan.packages_inside(packages):
        key, place = "hackage/%s-%s" % (p.name, p.version), "haskell/%s-%s" % (p.name, p.version)
        files = sources.tree(key)
        licence, named = described(files, p.name, p.version, key)
        add(place, texts_of(sources, files, p.name, named, key), Row(p.name, p.version, licence, place, mapping.READS.get(p.name, "")))
        trees[place] = ("hackage", p.name, files)
    ghc = sources.tree("ghc")
    places = scan.library_places(ghc)
    for library in libraries:
        name, _, number = library.rpartition("-")
        key, place = "ghc/" + library, "ghc/" + library
        files = scan.below(ghc, places[library])
        licence, named = described(files, name, number, key)
        add(place, texts_of(sources, files, name, named, key), Row(name, number, licence, place, mapping.READS.get(name, "")))
        trees[place] = ("ghc", name, files)
    for w in works:
        if w.on in ("all", target.split("-")[0], target):
            require(w.licence in mapping.ASKS, "nobody has read what the licence %s of %s asks" % (w.licence, w.name))
            declared = fields(sources.text(w.cabal).decode("utf-8", "replace")).get("license") if w.cabal else w.licence
            require(declared == w.licence, "%s declares the licence %s, and mapping.py says %s" % (w.name, declared, w.licence))
            require(bool(w.texts) != bool(w.place) and (not w.place or w.place in trees), "%s has no text, or two places for it" % w.name)
            place = w.place or "works/" + w.name
            add(place, {f: sources.text(address) for f, address in w.texts.items()}, Row(w.name, w.version, w.licence, place, w.remark))
    texts["sources/" + mapping.SUFFIX_LIST[0]] = sources.text(mapping.SUFFIX_LIST[1])
    absent = {name: a for name, a in mapping.ABSENT.items() if a.on in ("all", target.split("-")[0])}
    native.check_farsh(sources, texts, rows)
    native.check_sources(sources, target, texts, rows)
    return Expected(texts, rows, trees, suffix_table(sources), absent)


# ------------------------------------------------------------------ the public suffix list

def suffix_trees(text):
    """The rules and the exceptions as upstream's generator (publicsuffixlist/Create.hs) reads them: labels from the
    right, and the node at the end of a rule becomes empty, whatever it held before."""
    def insert(tree, labels):
        return dict(tree, **{labels[0]: insert(tree.get(labels[0], {}), labels[1:])}) if labels else {}
    trees = [{}, {}]
    for line in text.split("\n"):
        word = (line.split() or [""])[0]
        if word and not word.startswith("//"):
            exception = word.startswith("!")
            labels = [l if l.isascii() else "xn--" + l.encode("punycode").decode("ascii") for l in reversed(word.lstrip("!").lower().split("."))]
            trees[exception] = insert(trees[exception], labels)
    return trees


def serialized(tree):
    return b"".join(k.encode("ascii") + b"\0" + serialized(tree[k]) for k in sorted(tree)) + b"\0"


def suffix_table(sources):
    """The table that the shipped list gives; it has to be the one in http-client's locked source."""
    module = sources.text(mapping.SUFFIX_TABLE).decode("utf-8")
    literal = re.search(r'^serializedDataStructure = "(.*)"$', module, re.M)
    require(literal and "\\" not in re.sub(r"\\NUL|\\&", "", literal.group(1)), "the table in http-client cannot be read")
    held = literal.group(1).replace("\\NUL", "\0").replace("\\&", "").encode("ascii")
    made = b"".join(map(serialized, suffix_trees(sources.text(mapping.SUFFIX_LIST[1]).decode("utf-8"))))
    require(made == held, "the shipped list of public suffixes does not give the table that is compiled into http-client")
    return held


def program_differences(program, expected, held_rows):
    """What the program has inside, against the rows of the archive. GHC stores a NUL in a string as two bytes."""
    wrong = []
    if expected.suffix_table.replace(b"\0", b"\xc0\x80") in program or expected.suffix_table in program:
        for name in ("publicsuffixlist", "public-suffix-list"):
            if name not in held_rows:
                wrong.append("the program has the table of public suffixes inside, and COMPONENTS.tsv has no %s" % name)
    for name, absent in expected.absent.items():
        if any(w in program for w in absent.witnesses):
            wrong.append("the program has %s inside (%s), and no archive has its terms" % (name, absent.what))
    return wrong


# ------------------------------------------------------------------ the comparison

def excluded(origin, name, path, compiled=()):
    """The rule under which a file needs no extract, or None. `compiled` is what a library of the package compiles."""
    return next((e.name for e in mapping.EXCLUDED if e.on in ("all", origin, name) and not (e.by_name and path in compiled) and re.fullmatch(e.path, path)), None)


def statements(data):
    """The lines of a file that name a holder, or None when nothing in it does. A statement may go over two lines."""
    if not STATEMENT.search(data):
        return None
    return [line.decode("utf-8", "replace").strip() for line in data.replace(b"\r\n", b"\n").split(b"\n") if STATEMENT.search(line)]


def stated(expected):
    """{place: {file that needs an extract: its lines that name a holder}}."""
    found = {}
    for place, (origin, name, files) in expected.trees.items():
        cabal = next(data for f, data in files.items() if re.fullmatch(re.escape(name) + r"\.cabal(\.in)?", f))
        compiled = scan.compiled(cabal.decode("utf-8", "replace"), files)
        found[place] = {f: said for f, said in ((f, statements(data)) for f, data in files.items() if not excluded(origin, name, f, compiled)) if said is not None}
    return found


def parse_extract(text):
    """[(files, comment)] of a NOTICES-IN-SOURCE.txt."""
    blocks, files, lines = [], [], []
    for line in text.split("\n"):
        if line.startswith(MARK):
            if lines:
                blocks.append((files, "\n".join(lines).strip("\n")))
                files, lines = [], []
            files = files + [line[len(MARK):]]
        else:
            lines.append(line)
    return blocks + [(files, "\n".join(lines).strip("\n"))]


def extract_differences(place, files, needed, text):
    wrong, named, terms, held = [], set(), {}, {}
    smooth = lambda t: t.replace("\r\n", "\n")
    begun = lambda t: {re.sub(r"\W+", " ", m).lower() for m in TERMS.findall(re.sub(r"[\s*#/;-]+", " ", t))}
    for paths, comment in parse_extract(text) if text else []:
        if not paths or not comment:
            wrong.append("%s/%s has a part without a file or without words" % (place, EXTRACT))
        for path in paths:
            named.add(path)
            terms.setdefault(path, set()).update(begun(comment))
            held[path] = held.get(path, "") + comment + "\n"
            if path not in files or comment not in smooth(files[path].decode("utf-8", "replace")):
                wrong.append("%s/%s has words that do not stand in %s" % (place, EXTRACT, path))
    missing = sorted(set(needed) - named)
    if missing:
        wrong.append("%s/%s does not name %d files of its source that name a holder: %s" % (place, EXTRACT, len(missing), ", ".join(missing[:4])))
    for path in sorted(named - set(needed)):
        if path in files and statements(files[path]) is None:
            wrong.append("%s/%s names %s, in which this check finds no holder: it reads less than the code that writes" % (place, EXTRACT, path))
    for path in sorted(set(needed) & named):
        lost = [line for line in needed[path] if line not in held[path]]
        if lost:
            wrong.append("%s/%s lacks %d lines that name a holder in %s: %s" % (place, EXTRACT, len(lost), path, lost[0][:100]))
        if begun(files[path].decode("utf-8", "replace")) - terms[path]:
            wrong.append("%s/%s lacks the terms that stand in %s" % (place, EXTRACT, path))
    return wrong


def held_files(base):
    found = {}
    for directory, _below, files in os.walk(base):
        for f in files:
            path = os.path.join(directory, f)
            with open(path, "rb") as h:
                found[os.path.relpath(path, base)] = h.read()
    return found


def differences(expected, base, needed=None):
    """Everything in the directory licenses/ that is not what the sources give."""
    wrong, held = [], held_files(base)
    compiler = expected.texts.get("ghc/rts-1.0.2/LICENSE")
    lists = "sources/" + mapping.SUFFIX_LIST[0]
    mine = {f for f in held if not f.startswith("sources/") and f not in GENERATED and os.path.basename(f) != EXTRACT} | ({lists} & set(held))
    for f in sorted(set(expected.texts) - mine):
        wrong.append("%s is not there" % f)
    for f in sorted(mine - set(expected.texts)):
        wrong.append("%s is there, and no component has it" % f)
    for f in sorted(mine & set(expected.texts)):
        if held[f] != expected.texts[f]:
            wrong.append("%s is not the text of its source%s" % (f, ": it is the licence of the compiler" if held[f] == compiler else ""))
    wrong += row_differences(expected.rows, held.get("COMPONENTS.tsv", b"").decode("utf-8", "replace"))
    needed = stated(expected) if needed is None else needed
    for place, (_origin, _name, files) in sorted(expected.trees.items()):
        wrong += extract_differences(place, files, needed[place], held.get("%s/%s" % (place, EXTRACT), b"").decode("utf-8", "replace"))
    places = {"%s/%s" % (p, EXTRACT) for p in expected.trees}
    wrong += ["%s is there, and no component has it" % f for f in sorted(held) if os.path.basename(f) == EXTRACT and f not in places and not f.startswith("sources/")]
    return wrong


def parse_rows(text):
    lines = text.splitlines()
    rows = [l.split("\t") for l in lines[1:]]
    if not lines or lines[0] != HEADER or any(len(r) != 6 or not r[3] for r in rows):
        return None
    return [Row(name, version, licence, place, remark) for name, version, licence, _what, place, remark in rows]


def row_differences(rows, text):
    held = parse_rows(text)
    if held is None:
        return ["COMPONENTS.tsv is not a table of components"]
    wrong = []
    wanted = {r.component + " " + r.version: r._replace(place="licenses/" + r.place) for r in rows}
    found = {r.component + " " + r.version: r for r in held}
    if len(found) != len(held):
        wrong.append("COMPONENTS.tsv has a component twice")
    wrong += ["COMPONENTS.tsv has no %s" % k for k in sorted(set(wanted) - set(found))]
    wrong += ["COMPONENTS.tsv has %s, which is no component" % k for k in sorted(set(found) - set(wanted))]
    for k in sorted(set(found) & set(wanted)):
        for field in ("licence", "place", "remark"):
            if getattr(found[k], field) != getattr(wanted[k], field):
                wrong.append("COMPONENTS.tsv says %r of %s for the %s; its source gives %r" % (getattr(found[k], field), k, field, getattr(wanted[k], field)))
    return wrong


def check(expected, tree, needed=None):
    """Refuses an unpacked archive with any difference, and says all of them."""
    base = os.path.join(tree, "licenses")
    held = parse_rows(held_text(os.path.join(base, "COMPONENTS.tsv"))) or []
    with open(os.path.join(tree, "libexec/nokori-meter/nokori"), "rb") as f:
        program = f.read()
    wrong = differences(expected, base, needed) + program_differences(program, expected, {r.component for r in held})
    require(not wrong, "%d differences between the notices and their sources:\n%s" % (len(wrong), "\n".join(wrong)))


def held_text(path):
    if not os.path.isfile(path):
        return ""
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()
