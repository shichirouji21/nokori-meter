"""Looks for works of other projects in the exact sources of the program, and holds a person's answer to every find.

  python3 scan.py leads  --sources DIR --packages DIR --gmp FILE [--only INPUT]
      prints each lead without an answer, with what was seen; with --only every lead of one input
  python3 scan.py inputs --sources DIR --packages DIR --gmp FILE
      prints the lines of dispositions.tsv that say which inputs were read, for the sources as they are now
  python3 scan.py check  --sources DIR --packages DIR --gmp FILE
      refuses a lead without an answer, an answer without a lead, and an answer that names a work without a row

A lead is a file, or a directory of sources, with one signal:
  dirs     the package compiles its library from more than one directory
  text     a file below the top that is called like a licence
  c        a directory with C, assembly, Cmm or JavaScript
  data     much data: over 4000 characters in strings, over 400 numbers, or one string with 64 escapes
  made     a mark of a generated file
  from     a statement of origin
  names    a licence in a comment that is not the package's own
  holder   a copyright holder whom the package's own licence and Cabal file do not name
In GMP and libffi, which have rows of their own as a whole, only text, from, names and holder count.

README.md, "Whose code is inside", says where this ends. A scan gives leads; a person reads them."""

import argparse
import collections
import concurrent.futures
import os
import re
import sys

import lock
import mapping
import pins
from common import Refused, read_text, require, sha256_file

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKOUT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
DISPOSITIONS = os.path.join(HERE, "dispositions.tsv")
# This repository's own compiled sources.
OWN = ("src", "app", "cbits", ".github/scripts/release/launcher.c")
LAUNCHER = OWN[-1]
SIGNALS = ("dirs", "text", "c", "data", "made", "from", "names", "holder")
FOREIGN = ("text", "from", "names", "holder")
ANSWERS = ("work", "component", "own", "terms", "aside", "absent")

CODE = re.compile(r"\.(hs|hsc|lhs|x|y|ly|hs-boot|c|cc|cpp|h|hh|hpp|S|s|asm|cmm|js|inc|table|def|pp|template|hsinc|m4|awk|pl|py|sh)$")
MODULE = re.compile(r"\.(hs|lhs|hsc|x|y|ly|chs|hs-boot|lhs-boot)$")
C_FIELDS = ("c-sources", "cxx-sources", "asm-sources", "cmm-sources", "js-sources")
COMPILED_C = re.compile(r"\.(c|cc|cpp|S|s|asm|cmm|js)$")
# Not part of a library, unless its Cabal file says that the library compiles the file (see `compiled`): QuickCheck has its
# modules in src/Test/QuickCheck/. The scan refuses when a library's own Cabal file names such a directory.
ASIDE = re.compile(r"(^|/)(tests?|testsuite|bench|benchmarks?|examples?|docs?|fuzz|compat-tests|test-data)(/|$)", re.I)
GMP_ASIDE = re.compile(r"(demos|tune|cxx|mini-gmp)/")
CALLED_LICENCE = re.compile(r"(.*[-_.])?(licen[cs]es?|copying|notice|copyright|unlicense)([-_.].*)?", re.I)

COMMENT = re.compile(r"/\*.*?\*/|\{-.*?-\}|(?:^[ \t]*(?://|--|#|;+|dnl)[^\n]*\n)+|//[^\n]*|[ \t]--[ -][^\n]*", re.S | re.M)
STRING = re.compile(r'"(?:[^"\\\n]|\\.|\\\n\s*\\)*"', re.S)
ESCAPE = re.compile(r"\\(?:[A-Z]{2,3}\d?|x[0-9a-fA-F]+|\d+|[abfnrtv])")
NUMBER = re.compile(r"(?<![\w.])(?:0[xX][0-9a-fA-F]+|\d+)(?:#+|[uUlL]+)?(?![\w.])|'\\x?[0-9a-fA-F]+'")
STRINGS, ESCAPES, NUMBERS = 4000, 64, 400

# Words of a licence that would read like a statement of origin.
BOILER = re.compile(r"products\s+derived\s+from\s+this|PROVIDED\s+BY\s+THE", re.I)
MADE = re.compile(r"(?i:auto(matically|matic)?[- ]?generated|machine[- ]generated|do not (edit|modify)|this (file|module|code|table|header) (was|is|has been) (created|produced|generated|built))"
                  r"|\bGenerated (by|from|using|with|on)\b")
FROM = re.compile(r"\b((taken|copied|adapted|adopted|borrowed|stolen|lifted|ported|cribbed|excerpted|transcribed|transliterated|vendored|backported|pinched|nicked|ripped|snarfed|pulled) "
                  r"((almost|more or less|mostly|largely|directly|verbatim|straight|shamelessly|heavily|partly|off|with \w+|on the implementation) )*(from|of)\b"
                  r"|(verbatim|straight|loose|modified|direct|literal) (copy|port|translation|version|transliteration) (of|from)\b|port of\b|derivative of\b|derived from (the )?([A-Z@\"'<`]|public|code)"
                  r"|(?<!the implementation is )based (up)?on (the )?(code|work|implementation|source|original|idea|([\w'-]+ ){1,3}(code|source|implementation|package|library))"
                  r"|\bcop(y|ies) of (the |a )?[\w@'\"<.-]+ (module|package|library|code|function|implementation)\b|\bcopy[- ]?(and[- ])?paste|\bcredits? (to|goes)\b|stackoverflow\.com|stack-overflow"
                  r"|https?://[^\s]*/(blob|raw|src)/[^\s]*\.(c|cc|cpp|h|hpp|go|py|rs|js|java|hs)\b"
                  r"|original(ly)? (author|code|source|implementation|written|developed)\b|(is|are|was|were|code|originally|algorithm|module|implementation|author:?) (written|contributed) by\b"
                  r"|courtesy of\b|\bfollow(s|ing)? (closely )?(the|an?) ([\w'+-]+ ){0,3}implementation\b|\bimplementation (is |was )?by\b|\binspired (by|from|on)\b|\bbased (up)?on:? (the )?<?https?:)", re.I)
NAMES = re.compile(r"(\bSPDX-License|\bGNU (Lesser |Library )?General Public|\bL?GPL\b|\bApache License|\bMozilla Public|\bMPL[- ]?[12]|\bMIT[- ](style )?licen[cs]e|\bBSD[- ]?(style|[234][- ]clause|licen[cs]e)"
                   r"|\bpublic[- ]domain|\bCC0\b|creative ?commons|\bISC licen[cs]e|\bUnicode(,)? (Inc|licen[cs]e|terms)|\bBoost Software|Permission is hereby granted|Permission to use, copy|Redistribution and use in source)", re.I)
HOLDER = re.compile(r"(?:copyright|\(c\)|©)[^\n]*", re.I)
FAMILIES = (("gpl", r"GNU (Lesser |Library )?General Public|\bL?GPL\b"), ("apache", r"apache"), ("mpl", r"mozilla|\bMPL"), ("mit", r"\bMIT|Permission is hereby granted"), ("isc", r"\bISC\b|Permission to use, copy"),
            ("public domain", r"public[- ]domain|CC0|creative ?commons"), ("unicode", r"unicode"), ("boost", r"boost"), ("bsd", r"\bBSD|Redistribution and use"), ("other", r""))
COMMON_WORDS = set("copyright rights reserved contributors authors university license licence with from this that software file code https http github gmail maintainer project version stability portability module "
                   "style source notice haskell".split())

Answer = collections.namedtuple("Answer", "input pattern number answer reason")


# ------------------------------------------------------------------ calculations

def families(text):
    return {name for name, form in FAMILIES if form and re.search(form, text, re.I)}


def family(said):
    return next(name for name, form in FAMILIES if re.search(form, said, re.I))


def words(text):
    return {w for w in re.findall(r"[a-z]{4,}", text.lower())} - COMMON_WORDS


def library_fields(cabal):
    """{field: words} of a package's libraries together: who depends on a package gets nothing else of it. A common part
    counts when a library imports it, and every branch of a condition counts."""
    parts, part, field = {}, "library", None
    for line in cabal.splitlines():
        found = re.match(r"(?i)(library|executable|test-suite|benchmark|common|foreign-library|flag|source-repository|custom-setup)\b[ \t]*(\S*)", line)
        if found:
            kind = found.group(1).lower()
            part, field = {"library": "library", "foreign-library": "library", "common": "common " + found.group(2).lower()}.get(kind, "other"), None
            continue
        if line.strip().startswith("--"):
            continue
        if re.match(r"\s*((if|elif|else)\b|\})", line):
            field = None
            continue
        found = re.match(r"\s*([\w-]+)\s*:\s*(.*)$", line)
        field, rest = (found.group(1).lower(), found.group(2)) if found else (field, line.strip())
        parts.setdefault(part, {}).setdefault(field, []).extend(v for v in re.split(r"[,\s]+", rest) if v)
    found, waiting, seen = {}, ["library"], set()
    while waiting:
        name = waiting.pop()
        if name in seen:
            continue
        seen.add(name)
        held = parts.get(name, {})
        waiting += ["common " + v.lower() for v in held.get("import", [])]
        for f, words_of in held.items():
            found.setdefault(f, []).extend(words_of)
    return found


def places(fields, *names):
    return {re.sub(r"^\./", "", d.strip("/")) or "." for f in names for d in fields.get(f, [])}


def library_parts(cabal):
    """(directories, C sources) of a package's libraries."""
    fields = library_fields(cabal)
    return sorted(places(fields, "hs-source-dirs", "hs-source-dir")), sorted({s for f in C_FIELDS for s in fields.get(f, [])})


def compiled(cabal, files):
    """The files that a library of this package compiles, by its Cabal file: its modules in its directories, its C sources
    and what lies where it looks for headers. The name of a directory says nothing about that."""
    fields = library_fields(cabal)
    below = lambda d, path: path if d == "." else d + "/" + path
    modules = {m.strip(",").replace(".", "/") for f in ("exposed-modules", "other-modules") for m in fields.get(f, [])}
    wanted = {below(d, m) for d in places(fields, "hs-source-dirs", "hs-source-dir") or {"."} for m in modules}
    named = {re.sub(r"^\./", "", s) for f in C_FIELDS + ("includes", "install-includes") for s in fields.get(f, [])}
    headers = tuple(d + "/" for d in places(fields, "include-dirs") if d != ".")
    return {p for p in files if MODULE.sub("", p) in wanted and MODULE.search(p) or p in named or headers and p.startswith(headers)}


def leads(files, own, cabal=None, signals=SIGNALS, aside=None):
    """{(path, signal): [what was seen]}. `files` is {path: content}, `own` the text that names the package's own people
    and licence. Every statement of a file is in its lead, not only the first."""
    found, known, mine = {}, words(own), families(own)

    def say(path, signal, what):
        what = re.sub(r"\s+", " ", what).strip()
        if signal in signals and what not in found.setdefault((path, signal), []):
            found[path, signal].append(what)
    if cabal is not None:
        dirs, sources = library_parts(cabal)
        for d in dirs + [os.path.dirname(s) for s in sources]:
            require(not ASIDE.search(d), "a library is compiled from %s, which the scan sets aside" % d)
        for d in dirs if len(dirs) > 1 else ():
            say(d + "/", "dirs", ", ".join(dirs))
    in_c, inside = collections.Counter(), compiled(cabal, files) if cabal is not None else ()
    for path, data in sorted(files.items()):
        if path not in inside and (ASIDE.search(path) or aside and aside.match(path)):
            continue
        if "/" in path and CALLED_LICENCE.fullmatch(os.path.basename(path)):
            say(path, "text", "called like a licence")
        if not CODE.search(path):
            continue
        text = data.decode("utf-8", "replace")
        if cabal is not None and COMPILED_C.search(path):
            in_c[os.path.dirname(path) or "."] += 1
        code = COMMENT.sub("\n", text)
        strings = STRING.findall(code)
        size, numbers, escapes = sum(map(len, strings)), len(NUMBER.findall(code)), max((len(ESCAPE.findall(s)) for s in strings), default=0)
        if size > STRINGS or numbers > NUMBERS or escapes >= ESCAPES:
            say(path, "data", "%d characters in strings, %d numbers, %d escapes in one string" % (size, numbers, escapes))
        for c in COMMENT.finditer(text):
            c = BOILER.sub(" ", re.sub(r"\s*\n[\s*#;/|-]*", " ", c.group(0)))
            for signal, form in (("made", MADE), ("from", FROM), ("names", NAMES)):
                for m in form.finditer(c):
                    if signal != "names" or family(m.group(0)) not in mine:
                        say(path, signal, c[max(0, m.start() - 60):m.end() + 100])
            for m in HOLDER.finditer(c):
                said = m.group(0)[:160]
                if re.search(r"\d{4}|\bby\b", said) and words(said) and not words(said) & known:
                    say(path, "holder", said)
    for d, n in in_c.items():
        say(d + "/", "c", "%d files" % n)
    return {k: v for k, v in found.items() if v}


def one(given):
    return leads(*given)


def parse_dispositions(text):
    """({input: checksum}, [Answer]) of dispositions.tsv."""
    read, answers = {}, []
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith("#") or not line:
            continue
        fields = line.split("\t")
        if fields[0] == "input":
            require(len(fields) == 3 and re.fullmatch(r"[0-9a-f]{64}", fields[2]) and fields[1] not in read, "dispositions line %d is no input" % number)
            read[fields[1]] = fields[2]
            continue
        require(fields[0] == "lead" and len(fields) == 6 and re.fullmatch(r"0|[1-9]\d*", fields[3]) and len(fields[5]) > 5, "dispositions line %d is no answer" % number)
        answer = Answer(fields[1], fields[2], int(fields[3]), fields[4], fields[5])
        kind, _, name = answer.answer.partition(":")
        require(kind in ANSWERS and bool(name) == (kind in ("work", "component", "absent")), "dispositions line %d has the answer %r" % (number, answer.answer))
        require(answer.number or kind in ("work", "absent") and "*" not in answer.pattern, "dispositions line %d: without a lead, one file and the work in it have to be named" % number)
        answers.append(answer)
    require(read and answers, "the dispositions are empty")
    return read, answers


def matches(pattern, path):
    """A pattern is a path in which * stands for a part of a name, and ** for anything."""
    form = "".join({"**": ".*", "*": "[^/]*"}.get(p, re.escape(p)) for p in re.split(r"(\*\*|\*)", pattern))
    return re.fullmatch(form, path) is not None


def compare(found, answers, works, components, absent):
    """What is wrong between the leads {input: {(path, signal): seen}} and the answers. Empty when each lead has exactly
    one answer, each answer as many leads as it says, and each name that an answer gives is known."""
    wrong, counted = [], collections.Counter()
    for given, held in sorted(found.items()):
        mine = [a for a in answers if a.input == given]
        for (path, signal), seen in sorted(held.items()):
            fitting = [a for a in mine if matches(a.pattern, path)]
            if len(fitting) != 1:
                wrong.append("%s: %s (%s) has %s: %s" % (given, path, signal, "no answer" if not fitting else "%d answers" % len(fitting), seen[0][:160]))
            counted.update(fitting)
    known = {"work": works, "component": components, "absent": absent}
    for a in answers:
        kind, _, name = a.answer.partition(":")
        if counted[a] != a.number:
            wrong.append("%s: the answer for %s is for %d leads, and there are %d" % (a.input, a.pattern, a.number, counted[a]))
        if kind in known and name not in known[kind]:
            wrong.append("%s: the answer for %s names the %s %s, which has no row" % (a.input, a.pattern, kind, name))
    double = [a for a, n in collections.Counter((a.input, a.pattern) for a in answers).items() if n > 1]
    return wrong + ["%s: %s is answered twice" % d for d in double]


# ------------------------------------------------------------------ which inputs

def packages_inside(packages):
    """The locked packages whose code goes into the program: its own, and the generators whose templates end up there."""
    return [p for p in packages if p.use == "program" or p.name in mapping.GENERATORS]


def own_files(checkout):
    found = []
    for top in OWN:
        path = os.path.join(checkout, top)
        found += [path] if os.path.isfile(path) else [os.path.join(d, f) for d, _b, files in os.walk(path) for f in files]
    return sorted(os.path.relpath(p, checkout) for p in found)


def inputs(packages, checkout):
    """{input: checksum} of everything that has to have been read."""
    found = {"hackage/%s-%s" % (p.name, p.version): p.source for p in packages_inside(packages)}
    found.update({"ghc": pins.NOTICE_SOURCES["ghc"].sha256, "gmp": pins.GMP_SHA256})
    found.update(("native/" + key, source.sha256) for key, source in pins.NOTICE_SOURCES.items()
                 if key in ("FARSH", "musl") or key.startswith("gcc/"))
    found.update(("own/" + f, sha256_file(os.path.join(checkout, f))) for f in own_files(checkout))
    return found


def check_recorded(checkout=CHECKOUT, text=None, packages=None):
    """Needs no sources: the answers were written for exactly these inputs, and the launcher that build.py compiles is the
    one of the released source. It lies beside the scripts, and yet it is a part of the program and not a script."""
    require(sha256_file(os.path.join(CHECKOUT, LAUNCHER)) == sha256_file(os.path.join(checkout, LAUNCHER)),
            "these scripts have another launcher.c than the source; for a tagged source it cannot be corrected (docs/releasing.md)")
    read, _answers = parse_dispositions(read_text(DISPOSITIONS) if text is None else text)
    now = inputs(lock.read_lock() if packages is None else packages, checkout)
    other = sorted(k for k in set(read) | set(now) if read.get(k) != now.get(k))
    require(not other, "not read for works of others in this form (dispositions.tsv): %s" % ", ".join(other[:8]))


# ------------------------------------------------------------------ with the sources

def library_places(tree):
    """{NAME-VERSION: directory} of GHC's libraries, by the Cabal files in its source."""
    found = {}
    wanted = {l.rsplit("-", 1)[0]: l for l in pins.GHC_LIBRARIES}
    for path in tree:
        name = re.fullmatch(r"((?:libraries/.*|rts))/([\w-]+)\.cabal(\.in)?", path)
        if name and name.group(2) in wanted and os.path.basename(name.group(1)) == name.group(2) and path.count("/") <= 3:
            require(wanted[name.group(2)] not in found, "GHC's source has %s twice" % name.group(2))
            found[wanted[name.group(2)]] = name.group(1)
    missing = sorted(set(pins.GHC_LIBRARIES) - set(found))
    require(not missing, "GHC's source has no %s" % ", ".join(missing))
    return found


def below(tree, place):
    return {f[len(place) + 1:]: data for f, data in tree.items() if f.startswith(place + "/")}


def jobs(sources, packages, checkout):
    """{name: the arguments of `leads`} for every input. GHC's source is one job for each library."""
    found = {}
    plain = lambda data: data.decode("utf-8", "replace")
    for p in packages_inside(packages):
        name = "hackage/%s-%s" % (p.name, p.version)
        files = sources.tree(name)
        cabal = plain(next(d for f, d in files.items() if re.fullmatch(r"[^/]+\.cabal", f)))
        found[name] = (files, cabal + "".join(plain(d) for f, d in files.items() if "/" not in f and CALLED_LICENCE.fullmatch(f)), cabal)
    ghc = sources.tree("ghc")
    team = plain(ghc["LICENSE"]) + " GHC Team Glasgow"
    for library, place in library_places(ghc).items():
        files = below(ghc, place)
        cabal = plain(next(d for f, d in files.items() if re.fullmatch(r"[^/]+\.cabal(\.in)?", f)))
        found["ghc/" + library] = (files, cabal + team + plain(files.get("LICENSE", b"")), cabal)
    # Its configure step copies fs.c into the runtime system and ghc-internal.
    found["ghc/utils-fs"] = (below(ghc, "utils/fs"), team)
    libffi, gmp = sources.tree("libffi"), sources.tree("gmp")
    found["ghc/libffi"] = (libffi, plain(libffi["LICENSE"]), None, FOREIGN)
    found["gmp"] = (gmp, "".join(plain(gmp[f]) for f in ("AUTHORS", "COPYING", "COPYING.LESSERv3")) + " Free Software Foundation", None, FOREIGN, GMP_ASIDE)
    licence = read_text(os.path.join(checkout, "LICENSE"))
    for f in own_files(checkout):
        with open(os.path.join(checkout, f), "rb") as held:
            found["own/" + f] = ({f: held.read()}, licence)
    return found


def look(sources, packages=None, checkout=CHECKOUT, only=None):
    """{input: leads}, the largest first so that no process is left alone with one at the end."""
    todo = {k: v for k, v in jobs(sources, lock.read_lock() if packages is None else packages, checkout).items() if only in (None, k)}
    order = sorted(todo, key=lambda k: -sum(map(len, todo[k][0].values())))
    with concurrent.futures.ProcessPoolExecutor(max(2, (os.cpu_count() or 2) // 2)) as pool:
        return dict(zip(order, pool.map(one, [todo[k] for k in order])))


def names_known(packages):
    works = {w.name for w in mapping.WORKS}
    return works, {"%s-%s" % (p.name, p.version) for p in packages_inside(packages)} | set(pins.GHC_LIBRARIES), set(mapping.ABSENT)


def check_answers(found, answers=None):
    """Every lead that was found has its answer."""
    answers = parse_dispositions(read_text(DISPOSITIONS))[1] if answers is None else answers
    wrong = compare(found, answers, *names_known(lock.read_lock()))
    require(not wrong, "%d answers are missing or wrong:\n%s" % (len(wrong), "\n".join(wrong[:40])))


def check_read(sources, answers=None, checkout=CHECKOUT):
    """The files that a person found, and that no lead marks, are there under the names that the answers give."""
    answers = parse_dispositions(read_text(DISPOSITIONS))[1] if answers is None else answers
    held = {k: v[0] for k, v in jobs(sources, lock.read_lock(), checkout).items()}
    wrong = ["%s: %s" % (a.input, a.pattern) for a in answers if not a.number and a.pattern not in held.get(a.input, ())]
    require(not wrong, "answers for files that are not there: %s" % ", ".join(wrong))


def check(sources, checkout=CHECKOUT):
    """Looks through the sources and refuses a lead without its answer. Returns the leads."""
    check_recorded(checkout)
    found = look(sources, checkout=checkout)
    check_answers(found)
    check_read(sources, checkout=checkout)
    return found


def main():
    import sources as evidence
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("leads", "inputs", "check"))
    for name in ("sources", "packages", "gmp"):
        ap.add_argument("--" + name, required=True)
    ap.add_argument("--only")
    a = ap.parse_args()
    try:
        held = evidence.Sources(a.sources, a.packages, a.gmp)
        if a.command == "check":
            print("%d leads, each with its answer" % sum(map(len, check(held).values())))
        elif a.command == "inputs":
            for name, sha256 in sorted(inputs(lock.read_lock(), CHECKOUT).items()):
                print("input\t%s\t%s" % (name, sha256))
        else:
            answers = parse_dispositions(read_text(DISPOSITIONS))[1] if os.path.exists(DISPOSITIONS) and not a.only else []
            for name, found in sorted(look(held, only=a.only).items()):
                for (path, signal), seen in sorted(found.items()):
                    if not any(x.input == name and matches(x.pattern, path) for x in answers):
                        print("\t".join((name, path, signal, " || ".join(seen))))
    except Refused as e:
        sys.exit("scan: %s" % e)


if __name__ == "__main__":
    main()
