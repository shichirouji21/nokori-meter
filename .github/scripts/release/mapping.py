"""Which works are inside an archive beside the packages themselves, where their texts come from, and what a person decided
after reading the sources. Data only: the code that writes the notices and the code that checks them both read it.

A text is named by an address (sources.py). An engineering reading of the licences, not legal advice."""

import collections

import pins

# name, version, licence, targets ("all" or a system), what it is, {file in licenses/works/NAME: address}, remark, and the
# address of the Cabal file that declares the licence, where the work has one
Work = collections.namedtuple("Work", "name version licence on what texts remark cabal")
Work.__new__.__defaults__ = ("", None)

WORKS = (
    Work("publicsuffixlist", "0.1", "BSD3", "all", "code by Myles C. Maxfield in the package http-client (publicsuffixlist/), which finds the public suffix of a domain",
         {"LICENSE": "publicsuffixlist-LICENSE"}, "its text has two conditions", "publicsuffixlist.cabal"),
    Work("public-suffix-list", "as in http-client-0.7.19", "MPL-2.0", "all", "Mozilla's list of public suffixes, as a table in the package http-client; its source is sources/public-suffix-list/effective_tld_names.dat",
         {"LICENSE": "MPL-2.0"}),
    Work("decaf", "in crypton-1.0.6", "MIT", "all", "the curve Ed448-Goldilocks in the package crypton (cbits/decaf), by Cryptography Research", {"LICENSE.txt": "decaf-LICENSE"}),
    Work("hoehrmann-utf8", "second form", "MIT", "all", "the two tables of Bjoern Hoehrmann's UTF-8 decoder in GHC's library text (Data.Text.Internal.Encoding.Utf8), and the decoder in the package streaming-commons (cbits/text-helper.c)",
         {"LICENSE": "hoehrmann-LICENSE"}, "Apache Flink's copy of the licence section of http://bjoern.hoehrmann.de/utf-8/decoder/dfa/; the code of the second form there carries a line for 2008-2010, which NOTICES-IN-SOURCE.txt of streaming-commons has"),
    Work("time-zone-database", "2025a", "public domain", "all", "IANA's time zones, as tables in the package tzdata", {"LICENSE": "tz-LICENSE"}),
    Work("unicode-character-database", "15.1.0, 16.0.0 and 10.0.0", "Unicode-3.0", "all", "tables in GHC's library ghc-internal and the package unicode-data (15.1.0), in GHC's library text (16.0.0) and in the package basement (10.0.0)",
         {"LICENSE": "Unicode-3.0"}, "SPDX's copy of Unicode's licence; the data files of all three versions name Unicode's terms of use by address"),
    Work("unicode-data-ghc", "in ghc-9.10.3", "BSD-3-Clause", "all", "the modules around those tables in ghc-internal", {"LICENSE": "ghc:libraries/ghc-internal/tools/ucd2haskell/LICENSE"}),
    Work("xxHash", "0.8.3", "BSD-2-Clause", "all", "the hash function of GHC's runtime system (rts/xxhash.h) and of the package hashable", {"LICENSE": "ghc:rts/xxhash.h:1-34"}),
    Work("md5-plumb", "1993", "public domain", "all", "the MD5 code in ghc-internal (cbits/md5.c), by Colin Plumb", {"LICENSE": "ghc:libraries/ghc-internal/cbits/md5.c:1-16"}),
    Work("singletons", "in ghc-9.10.3", "BSD3", "all", "class declarations in ghc-internal, copied from the package singletons", {"LICENSE": "singletons:LICENSE"}, cabal="singletons:singletons.cabal"),
    Work("lens", "in containers-0.7", "BSD2", "all", "alterF of Data.IntMap in GHC's library containers, from the package lens", {"LICENSE": "hackage/indexed-traversable-0.1.4:LICENSE"},
         "the text of lens 5.2.3; indexed-traversable was split off from it", "hackage/indexed-traversable-0.1.4:indexed-traversable.cabal"),
    Work("filepath-1.4.2.2", "1.4.2.2", "BSD3", "all", "an older filepath inside GHC's library template-haskell (vendored-filepath/)", {"LICENSE": "filepath:LICENSE"}, cabal="filepath:filepath.cabal"),
    Work("musl-strndup", "in ghc-9.10.3", "MIT", "all", "one function in GHC's runtime system (rts/RtsUtils.c), from the C library musl", {"COPYRIGHT": "musl:COPYRIGHT"}),
    Work("bspack", "in memory-0.18.0", "BSD3", "all", "Data.ByteArray.Pack in the package memory, by Nicolas Di Prima", {"LICENSE": "bspack:LICENSE"}, cabal="bspack:bspack.cabal"),
    Work("blaze-builder-enumerator", "in streaming-commons-0.2.3.1", "BSD3", "all", "Data.Streaming.ByteString.Builder in the package streaming-commons", {"LICENSE": "blaze-builder-enumerator:LICENSE"}, cabal="blaze-builder-enumerator:blaze-builder-enumerator.cabal"),
    Work("th-desugar", "in th-abstraction-0.7.2.0", "BSD3", "all", "a part of Language.Haskell.TH.Datatype in the package th-abstraction", {"LICENSE": "th-desugar:LICENSE"}, cabal="th-desugar:th-desugar.cabal"),
    Work("file-embed", "in th-compat-0.1.7", "BSD2", "all", "one function in the package th-compat", {"LICENSE": "file-embed:LICENSE"}, cabal="file-embed:file-embed.cabal"),
    Work("utf8-string", "in network-uri-2.6.4.2", "BSD3", "all", "two functions of Network.URI in the package network-uri, by Eric Mertens", {"LICENSE": "utf8-string:LICENSE"}, cabal="utf8-string:utf8-string.cabal"),
    Work("web-routes", "in http-types-0.12.4", "BSD3", "all", "the first form of a function of Network.HTTP.Types.URI in the package http-types, by Jeremy Shaw", {"LICENSE": "web-routes:LICENSE"}, cabal="web-routes:web-routes.cabal"),
    Work("bounded-rands", "in random-1.2.1.3", "MIT", "all", "one function of System.Random.Internal in the package random, after Melissa O'Neill's C++", {"LICENSE": "bounded-rands::1-26"}),
    Work("blaze-textual", "in bytestring-0.12.2.0", "BSD3", "all", "the encoding of large numbers in Data.ByteString.Builder.ASCII of GHC's library bytestring, by MailRank", {"LICENSE": "blaze-textual:LICENSE"}, cabal="blaze-textual:blaze-textual.cabal"),
    Work("bsd-execvp", "in ghc-9.10.3", "BSD-4-Clause-UC", "all", "a derivative of BSD's execvp in GHC's library unix (cbits/execvpe.c)", {"LICENSE": "ghc:libraries/unix/cbits/execvpe.c:32-67"},
         "the University of California withdrew the advertising clause in 1999"),
    Work("cc0", "1.0", "CC0-1.0", "all", "the text that Argon2, BLAKE2 and PBKDF2 in the package crypton refer to", {"LICENSE": "CC0-1.0"}),
    Work("llvm-elf-relocations", "in ghc-9.10.3", "NCSA", "linux", "the numbers of ELF relocations in GHC's runtime system", {"LICENSE": "ghc:rts/linker/ELFRelocs/LICENSE-LLVM.TXT"}),
    Work("libffi", "3.4.6", "MIT", "linux", "the foreign function library that GHC's Linux distributions link into the runtime system", {"LICENSE": "libffi:LICENSE"}),
    Work("dlmalloc", "in libffi-3.4.6", "public domain", "linux", "the memory allocator in libffi, by Doug Lea", {"LICENSE": "libffi:src/dlmalloc.c:2-5"}),
    Work("musl", pins.ALPINE_REVIEWED["musl"], "MIT", "linux", "the C library, as Alpine builds it", {"COPYRIGHT": "musl:COPYRIGHT"}),
    Work("gcc-runtime", pins.ALPINE_REVIEWED["gcc"], "GPL-3.0-or-later WITH GCC-exception-3.1", "linux", "the C compiler's runtime library",
         {"COPYING.RUNTIME": "GCC-exception-3.1", "COPYING3": "gmp:COPYINGv3"}),
)

# The fixed parts. GMP has two licences to choose from; its README and AUTHORS name its people.
GMP_LICENCE = "LGPL-3.0-or-later or GPL-2.0-or-later"
GMP_TEXTS = ("COPYING", "COPYING.LESSERv3", "COPYINGv2", "COPYINGv3", "README", "AUTHORS")
CERTIFICATES_TEXT = "MPL-2.0"

# The source of the public suffix list goes into every archive, outside the directory of the locked packages.
SUFFIX_LIST = ("public-suffix-list/effective_tld_names.dat", "effective_tld_names.dat")
# The module that has it as a table.
SUFFIX_TABLE = "hackage/http-client-0.7.19:publicsuffixlist/Network/PublicSuffixList/DataStructure.hs"

# These generators copy templates into the parser of the package toml-parser, so they are inside like a package.
GENERATORS = ("alex", "happy", "happy-lib")

# What has no licence file of its own: the text that applies, and why.
WITHOUT_TEXT = {
    "rts": ("ghc:LICENSE", "the compiler's licence: the runtime system has no file of its own, and belongs to the compiler"),
    "happy-lib": ("hackage/happy-2.2:LICENSE", "happy's licence: happy-lib is its library, from the same repository and the same authors"),
}

# A licence-like file that a package has beside the ones that its Cabal file names.
FURTHER_TEXTS = {"unicode-data": {"NOTICE": "the attribution that the Apache licence asks to pass on"}}

# Where the text says something else than the declaration.
READS = {
    "bifunctors": "its text has two conditions", "comonad": "its text has two conditions", "distributive": "its text has two conditions", "half": "its text has two conditions",
    "zlib": "its text has two conditions; the third is left blank on purpose",
    "time": "its text has no condition for binaries, and one against endorsement",
    "rts": "the text is the compiler's",
}

# What each declared licence asks for, and with what the archive answers. A licence that is not here was not read.
ASKS = {
    "BSD3": "the copyright line and the terms", "BSD-3-Clause": "the copyright line and the terms", "BSD2": "the copyright line and the terms", "BSD-2-Clause": "the copyright line and the terms",
    "BSD-4-Clause-UC": "the copyright line and the terms", "MIT": "the copyright line and the terms", "ISC": "the copyright line and the terms", "NCSA": "the copyright line and the terms",
    "Unicode-3.0": "the copyright line and the terms", "Zlib": "nothing for a program; the text is there all the same", "Apache-2.0": "the licence, and the NOTICE file where there is one",
    "public domain": "nothing; the statement is there", "CC0-1.0": "nothing; the text is there",
    "MPL-2.0": "the licence, where the source is, and no limit on anybody's rights in it: NOTICE.md and the source itself",
    "LGPL-3.0-or-later or GPL-2.0-or-later": "the licences, the source, and a way to relink: RELINKING.md", "GPL-3.0-or-later WITH GCC-exception-3.1": "nothing for a program that a compiler made; both texts are there",
}

# Works found in a linked library but not in the program, so that no archive has their texts: the terms of some are not
# stated. Every build looks for `objects` in the linker's map, and the check of an archive looks for `witnesses` in the
# program. A hit ends either; then the terms have to be found, or the owner has to be asked.
Absent = collections.namedtuple("Absent", "what objects witnesses")
ABSENT = {
    "simdutf": Absent("a C++ library in GHC's text, which GHC's own build leaves out", r"libHStext-[^/]*\.a\((simdutf|Simd)\S*\.o\)", (b"simdutf",)),
    "mime-table": Absent("the table in mime-types, made from lists of Apache and nginx", r"libHSmime-types-[^/]*\.a\(Mime\.o\)", (b"Network.Mime", b"application/vnd.lotus-1-2-3")),
    "blowfish": Absent("Crypto.Cipher.Blowfish in crypton, after BlowfishAux.hs by Doug Hoyte, of which its author says that it is under BSD, without a text",
                       r"libHScrypton-1[^/]*\.a\((Blowfish|Box)\.o\)", (b"Crypto.Cipher.Blowfish",)),
    "des": Absent("Crypto.Cipher.DES in crypton, by Ian Lynagh, from the package Crypto, which says that it is under BSD", r"libHScrypton-1[^/]*\.a\((DES|TripleDES)\.o\)", (b"Crypto.Cipher.DES", b"Crypto.Cipher.TripleDES")),
    "twofish": Absent("Crypto.Cipher.Twofish in crypton, after a file of Go's library for cryptography", r"libHScrypton-1[^/]*\.a\(Twofish\.o\)", (b"Crypto.Cipher.Twofish",)),
    "prim-ref": Absent("Data.Primitive.PrimVar in primitive, after a library of Edward Kmett that is not published under that name", r"libHSprimitive-[^/]*\.a\(PrimVar\.o\)", (b"Data.Primitive.PrimVar",)),
    "c2hs-loader": Absent("System.Posix.DynamicLinker in GHC's unix, derived from a module of c2hs", r"libHSunix-[^/]*\.a\((DynamicLinker|Prim|Module)\.o\)", (b"System.Posix.DynamicLinker",)),
}

# Files that hold a holder's statement and need no extract: name, where it applies, pattern of the path, and why.
Exclusion = collections.namedtuple("Exclusion", "name on path why")
EXCLUDED = (
    Exclusion("licence files", "all", r"(?i)(licen[cs]e|copying|notice)[^/]*", "shipped whole, beside the extract"),
    Exclusion("texts of works", "ghc-internal", r"tools/ucd2haskell/LICENSE", "shipped whole for the work unicode-data-ghc"),
    Exclusion("texts of works", "rts", r"linker/ELFRelocs/LICENSE-LLVM\.TXT", "shipped whole for the work llvm-elf-relocations"),
    Exclusion("absent works", "text", r"simdutf/.*", "simdutf in ABSENT, which every build and check look for"),
    Exclusion("Cabal files", "hackage", r"[^/]+\.cabal", "shipped beside the archive, in sources/packages/"),
    Exclusion("documentation", "all", r"(?i)(.*/)?(docs?|images)/.*|(.*/)?[^/]*\.(md|markdown|rst|txt|html|png|svg)", "not in the program"),
    Exclusion("tests and examples", "all", r"(?i)(.*/)?(tests?|testsuite|bench|benchmarks?|benchlib|examples?|fuzz|compat-tests|src-test|util)/.*", "not in the program"),
    Exclusion("build system", "all", r"(.*/)?(configure|configure\.ac|aclocal\.m4|config\.(guess|sub|rpath)|install-sh|Makefile|Setup\.l?hs|[^/]*\.m4|[^/]*\.mk)", "does not enter the program"),
    Exclusion("compressed files", "all", r".*\.(gz|xz|bz2|zip)", "a cache of a benchmark, and GHC's copy of GMP's source; the build takes that GMP out of the library and links its own"),
    Exclusion("time zone tables", "tzdata", r"tzdata/[^/]+\.tab", "the work time-zone-database"),
)
