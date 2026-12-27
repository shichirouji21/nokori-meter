"""Which works are inside an archive beside the packages themselves, where their texts come from, and what a person decided
after reading the sources. Data only: the code that writes the notices and the code that checks them both read it.

A text is named by an address (sources.py). An engineering reading of the licences, not legal advice."""

import collections
import struct

import pins

# name, version, licence, targets ("all", a system or one target), what it is, {file in licenses/works/NAME: address}, remark,
# the address of the Cabal file that declares the licence, where the work has one, and for a work without a text of its own
# the directory in licenses/ of the component that distributes it
Work = collections.namedtuple("Work", "name version licence on what texts remark cabal place")
Work.__new__.__defaults__ = ("", None, None)

# Words that the owner decided on. They say what is known, and neither that it is enough nor that it is not.
NO_LICENCE = "no licence stated by the origin; distributed by crypton under BSD-3-Clause"
ITOA_LICENCE = "its origin says: Released under GPLv3; distributed by bytestring under BSD-3-Clause"
DEQUE_LICENCE = "no software licence stated by the origin, which says Copyright 2013 ACM; distributed by GHC under BSD-3-Clause"
CLOCK_LICENCE = "its origin says: CC BY-SA 3.0; distributed by hourglass under BSD3"
POPCOUNT_LICENCE = "its origin says: CC BY-SA 3.0; distributed by text under BSD-2-Clause"
_NOT_NAMED = "the package does not name this origin; a comparison showed the same statements in the same order"

# First through last line of the opening terms in the pinned source. Keep a union for the two Linux CPUs.
FFI_TERMS = {
    "include/ffi.h.in": 26, "include/ffi_cfi.h": 26, "include/ffi_common.h": 29, "include/tramp.h": 26,
    "src/closures.c": 28, "src/prep_cif.c": 25, "src/tramp.c": 27, "src/types.c": 25,
    "src/debug.c": 23, "src/java_raw_api.c": 30, "src/raw_api.c": 25,
    "src/aarch64/ffi.c": 20, "src/aarch64/ffitarget.h": 20, "src/aarch64/internal.h": 19, "src/aarch64/sysv.S": 20,
    "src/x86/ffi64.c": 28, "src/x86/ffitarget.h": 28, "src/x86/ffiw64.c": 26, "src/x86/unix64.S": 27,
}
GCC_RUNTIME = {
    "libgcc/libgcc2.c": 24, "libgcc/libgcc2.h": 23, "libgcc/crtstuff.c": 25, "libgcc/unwind-dw2-fde.h": 24,
    "gcc/coretypes.h": 23, "gcc/tsystem.h": 24, "gcc/config/i386/i386.h": 23,
    "gcc/config/elfos.h": 25, "gcc/config/linux.h": 28, "gcc/config/gnu-user.h": 27,
    "libgcc/config/aarch64/lse.S": 24, "libgcc/config/aarch64/sfp-machine.h": 24, "libgcc/config/aarch64/sfp-exceptions.c": 22,
    "libgcc/config/aarch64/aarch64-asm.h": 23, "libgcc/config/aarch64/sync-cache.c": 24, "libgcc/config/aarch64/value-unwind.h": 23,
    "libgcc/config/i386/value-unwind.h": 23, "libgcc/config/i386/elf-lib.h": 21,
}
SOFT_FP = "LGPL-2.1-or-later with compiled-combination permission"
MUSL = "MIT with file-specific terms including BSD-2-Clause and Sun notices"

WORKS = (
    Work("publicsuffixlist", "0.1", "BSD3", "all", "code by Myles C. Maxfield in the package http-client (publicsuffixlist/), which finds the public suffix of a domain",
         {"LICENSE": "publicsuffixlist-LICENSE"}, "its text has two conditions", "publicsuffixlist.cabal"),
    Work("public-suffix-list", "as in http-client-0.7.19", "MPL-2.0", "all", "Mozilla's list of public suffixes, as a table in the package http-client; its source is sources/public-suffix-list/effective_tld_names.dat",
         {"LICENSE": "MPL-2.0"}),
    Work("decaf", "in crypton-1.0.6", "MIT", "all", "the curve Ed448-Goldilocks in the package crypton (cbits/decaf), by Cryptography Research", {"LICENSE.txt": "decaf-LICENSE"}),
    Work("openexr-half", "2.5.5", "BSD-3-Clause", "all", "the conversions between Float and Half in the package half (cbits/half.c, and the same in Haskell), after the class half of Industrial Light & Magic in OpenEXR",
         {"LICENSE": "openexr-half::1-33"}, _NOT_NAMED + " as half::convert and halfToFloat"),
    Work("saarinen-keccak", "in crypton-1.0.6", "MIT", "all", "the permutation of SHA-3 in the package crypton (cbits/crypton_sha3.c), after Markku-Juhani O. Saarinen's Keccak code", {"LICENSE": "tiny-sha3-LICENSE"},
         _NOT_NAMED + ", and the same tables, in the repository tiny_sha3"),
    Work("cai-utf8", "in bytestring-0.12.2.0", "MIT", "all", "the check of UTF-8 in GHC's library bytestring (cbits/is-valid-utf8.c), written by Koz Ross after Yibo Cai's code", {"LICENSE": "cai-utf8-LICENSE"},
         "the file names Koz Ross only, whose terms are in the extract of bytestring; a comparison showed the tables and statements of the repository cyb70289/utf8"),
    Work("chacha-merged", "20080118", "public domain", "all", "the setup of a key for ChaCha in the package crypton (cbits/crypton_chacha.c), after D. J. Bernstein's code", {"LICENSE": "chacha-merged::2-6"},
         _NOT_NAMED + "; the dedication is read in OpenBSD's copy"),
    Work("aes-tutorial", "in crypton-1.0.6", NO_LICENCE, "all", "the portable AES in the package crypton (cbits/aes/generic.c), after a tutorial on progressive-coding.com", {},
         "the page as archived on 2007-12-25; NOTICE.md says what is known", place="haskell/crypton-1.0.6"),
    Work("intel-gfmul", "in crypton-1.0.6", NO_LICENCE, "linux-x64", "gfmul_pclmuldq in the package crypton (cbits/aes/x86ni.c), after figure 5 of Intel's paper 323640", {},
         "only in programs for x86-64; NOTICE.md says what is known", place="haskell/crypton-1.0.6"),
    Work("itoa-0.4", "in bytestring-0.12.2.0", ITOA_LICENCE, "all", "the writing of whole numbers in GHC's library bytestring (cbits/itoa.c), inspired by http://www.jb.man.ac.uk/~slowe/cpp/itoa.html", {},
         "the page as archived on 2010-03-12; NOTICE.md says what is known", place="ghc/bytestring-0.12.2.0"),
    Work("deque-ppopp13", "in ghc-9.10.3", DEQUE_LICENCE, "all", "the work-stealing queue in GHC's runtime system (rts/WSDeque.c), after the C11 code in a paper by N.M. L\u00ea, A. Pop, A. Cohen and F.Z. Nardelli", {},
         "PPoPP 2013, https://doi.org/10.1145/2442516.2442524; NOTICE.md says what is known", place="ghc/rts-1.0.2"),
    Work("mach-clock", "in hourglass-0.2.12", CLOCK_LICENCE, "macos", "the clock for macOS in the package hourglass (cbits/unix.c), as in an answer by jbenet on Stack Overflow", {},
         "https://stackoverflow.com/a/6725161; NOTICE.md says what is known", place="haskell/hourglass-0.2.12"),
    Work("popcount-article", "in text-2.1.3", POPCOUNT_LICENCE, "linux-x64", "popcount16 in GHC's library text (cbits/measure_off.c), as in the article Hamming weight of Wikipedia", {},
         "only in programs for x86-64; NOTICE.md says what is known", place="ghc/text-2.1.3"),
    Work("hoehrmann-utf8", "second form", "MIT", "all", "the two tables of Bjoern Hoehrmann's UTF-8 decoder in GHC's library text (Data.Text.Internal.Encoding.Utf8), and the decoder in the package streaming-commons (cbits/text-helper.c)",
         {"LICENSE": "hoehrmann-LICENSE"}, "Apache Flink's copy of the licence section of http://bjoern.hoehrmann.de/utf-8/decoder/dfa/; the code of the second form there carries a line for 2008-2010, which NOTICES-IN-SOURCE.txt of streaming-commons has"),
    Work("time-zone-database", "2025a", "public domain", "all", "IANA's time zones, as tables in the package tzdata", {"LICENSE": "tz-LICENSE"}),
    Work("unicode-character-database", "15.1.0, 16.0.0 and 10.0.0", "Unicode-3.0", "all", "tables in GHC's library ghc-internal and the package unicode-data (15.1.0), in GHC's library text (16.0.0) and in the package basement (10.0.0)",
         {"LICENSE": "Unicode-3.0"}, "SPDX's copy of Unicode's licence; the data files of all three versions name Unicode's terms of use by address"),
    Work("unicode-data-ghc", "in ghc-9.10.3", "BSD-3-Clause", "all", "the modules around those tables in ghc-internal", {"LICENSE": "ghc:libraries/ghc-internal/tools/ucd2haskell/LICENSE"}),
    Work("FARSH", "d74ef3a", "MIT", "all", "the table from FARSH in both copies of xxHash 0.8.3", {"LICENSE": "FARSH"}),
    Work("ghc-utils-fs", "in ghc-9.10.3", "BSD-3-Clause", "all", "utils/fs files that GHC copies into rts and ghc-internal",
         {"LICENSE": "ghc:LICENSE", "fs.c.txt": "ghc:utils/fs/fs.c:1-10", "fs.h.txt": "ghc:utils/fs/fs.h:1-10"}),
    Work("xxHash", "0.8.3", "BSD-2-Clause", "all", "the hash function of GHC's runtime system (rts/xxhash.h) and of the package hashable", {"LICENSE": "ghc:rts/xxhash.h:1-34"}),
    Work("md5-plumb", "1993", "public domain", "all", "the MD5 code in ghc-internal (cbits/md5.c), by Colin Plumb", {"LICENSE": "ghc:libraries/ghc-internal/cbits/md5.c:1-16"}),
    Work("singletons", "in ghc-9.10.3", "BSD3", "all", "class declarations in ghc-internal, copied from the package singletons", {"LICENSE": "singletons:LICENSE"}, cabal="singletons:singletons.cabal"),
    Work("lens", "in containers-0.7", "BSD2", "all", "alterF of Data.IntMap in GHC's library containers, from the package lens", {"LICENSE": "lens:LICENSE"}, "the text of lens 5.2.3", "lens:lens.cabal"),
    Work("filepath-1.4.2.2", "1.4.2.2", "BSD3", "all", "an older filepath inside GHC's library template-haskell (vendored-filepath/)", {"LICENSE": "filepath:LICENSE"}, cabal="filepath:filepath.cabal"),
    Work("musl-strndup", "in ghc-9.10.3", "MIT", "all", "one function in GHC's runtime system (rts/RtsUtils.c), from the C library musl", {"COPYRIGHT": "musl-COPYRIGHT"}),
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
    Work("cc0", "1.0", "CC0-1.0", "all", "the text that Argon2, BLAKE2 and PBKDF2 in the package crypton refer to", {"LICENSE": "CC0-1.0"}, "the copy in the repository of BLAKE2"),
    Work("llvm-elf-relocations", "in ghc-9.10.3", "NCSA", "linux", "the numbers of ELF relocations in GHC's runtime system", {"LICENSE": "ghc:rts/linker/ELFRelocs/LICENSE-LLVM.TXT"}),
    Work("ryu", "in bytestring-0.12.2.0", "Apache-2.0 or BSL-1.0", "linux", "four tables of powers of five in GHC's library bytestring (cbits/aligned-static-hs-data.c), as in Ulf Adams's reference implementation of the algorithm Ryu",
         {"LICENSE-Apache2": "ryu-Apache-2.0", "LICENSE-Boost": "ryu-BSL-1.0", "COPYRIGHT": "ryu-d2s::1-16"},
         "only these tables are in the program, and not the modules that use them; the package names the paper and not this implementation, and a comparison showed the same values; see NOTICE.md"),
    Work("libffi", "3.4.6", "MIT", "linux", "the foreign function library that GHC's Linux distributions link into the runtime system", {
             "LICENSE": "libffi:LICENSE", **{p + ".txt": "libffi:%s:1-%d" % (p, end) for p, end in FFI_TERMS.items()}}),
    Work("dlmalloc", "in libffi-3.4.6", "public domain", "linux", "the memory allocator in libffi, by Doug Lea", {"LICENSE": "libffi:src/dlmalloc.c:2-5"}),
    Work("musl", pins.ALPINE_REVIEWED["musl"], MUSL, "linux", "the C library in the program and launcher, as Alpine builds it", {"COPYRIGHT": "musl:COPYRIGHT"},
         "see NOTICES.txt for the terms in individual source files, including TRE"),
    Work("gcc-runtime", pins.ALPINE_REVIEWED["gcc"], "GPL-3.0-or-later WITH GCC-exception-3.1", "linux", "the C compiler's runtime library",
         {"COPYING.RUNTIME": "GCC-exception-3.1", "COPYING3": "GCC-COPYING3",
          **{p + ".txt": "gcc/%s::1-%d" % (p, end) for p, end in GCC_RUNTIME.items()}}),
    Work("gcc-soft-fp", pins.ALPINE_REVIEWED["gcc"], SOFT_FP, "linux", "GCC arithmetic routines and headers",
         {"COPYING.LIB": "gcc/COPYING.LIB", "soft-fp.h.txt": "gcc/libgcc/soft-fp/soft-fp.h::1-26", "longlong.h.txt": "gcc/include/longlong.h::1-27"}),
    Work("gcc-config", pins.ALPINE_REVIEWED["gcc"], "GPL-3.0-or-later", "linux-arm64", "potential compiler input gcc/config/aarch64/aarch64.h",
         {"aarch64.h.txt": "gcc/gcc/config/aarch64/aarch64.h::1-19", "COPYING3": "GCC-COPYING3"},
         "this header does not state the runtime exception"),
)

# The fixed parts. GMP has two licences to choose from; its README and AUTHORS name its people.
GMP_LICENCE = "LGPL-3.0-or-later or GPL-2.0-or-later"
GMP_TEXTS = ("COPYING", "COPYING.LESSERv3", "COPYINGv2", "COPYINGv3", "README", "AUTHORS")
CERTIFICATES_TEXT = "MPL-2.0"
CERTIFICATES_REMARK = "the file names the licence by its address and brings no text; this is the copy in the repository of the Public Suffix List"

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
    MUSL: "the aggregate text and the individual grants, conditions and disclaimers",
    SOFT_FP: "the file-specific permissions for linked combinations and the matching LGPL text",
    "GPL-3.0-or-later": "identify the potential compiler input separately and give its own terms, see NOTICE.md",
    "BSD3": "the copyright line and the terms", "BSD-3-Clause": "the copyright line and the terms", "BSD2": "the copyright line and the terms", "BSD-2-Clause": "the copyright line and the terms",
    "BSD-4-Clause-UC": "the copyright line and the terms", "MIT": "the copyright line and the terms", "ISC": "the copyright line and the terms", "NCSA": "the copyright line and the terms",
    "Apache-2.0 or BSL-1.0": "the texts of both licences and the copyright line",
    "Unicode-3.0": "the copyright line and the terms", "Zlib": "nothing for a program; the text is there all the same", "Apache-2.0": "the licence, and the NOTICE file where there is one",
    NO_LICENCE: "not known: the origin grants nothing in writing; the terms of the package that distributes it are there",
    ITOA_LICENCE: "not judged here; the owner decided to say what is known", DEQUE_LICENCE: "not judged here; the owner decided to say what is known",
    CLOCK_LICENCE: "not judged here; the owner decided to say what is known", POPCOUNT_LICENCE: "not judged here; the owner decided to say what is known",
    "public domain": "nothing; the statement is there", "CC0-1.0": "nothing; the text is there",
    "MPL-2.0": "the licence, where the source is, and no limit on anybody's rights in it: NOTICE.md and the source itself",
    "LGPL-3.0-or-later or GPL-2.0-or-later": "the licences, the source, and a way to relink: RELINKING.md", "GPL-3.0-or-later WITH GCC-exception-3.1": "nothing for a program that a compiler made; both texts are there",
}

# Works found in a linked library but not in the program, so that no archive has their texts: the terms of some are not
# stated. Every build looks for `objects` in the linker's map, and the check of an archive looks for `witnesses` in the
# program. A hit ends either; then the terms have to be found, or the owner has to be asked. Without `objects` the linker may
# take the object: it holds other code as well, or the linker strips the routine afterwards. Then only the program can tell.
# `on` is the system of the programs that do not have it. A work with a row for one system has an entry here for the other.
# `symbols` are looked for in the whole map, where the name of an object does not tell modules apart (there are many Internal.o).
Absent = collections.namedtuple("Absent", "what component objects witnesses on symbols")
Absent.__new__.__defaults__ = ("all", None)
ABSENT = {
    "simdutf": Absent("a C++ library in GHC's text, which GHC's own build leaves out", "text", r"(simdutf|Simd)\S*\.o", (b"simdutf",)),
    "mime-table": Absent("the table in mime-types, made from lists of Apache and nginx", "mime-types", r"Mime\.o", (b"Network.Mime", b"application/vnd.lotus-1-2-3")),
    "blowfish": Absent("Crypto.Cipher.Blowfish in crypton, after BlowfishAux.hs by Doug Hoyte, of which its author says that it is under BSD, without a text",
                       "crypton", r"(Blowfish|Box)\.o", (b"Crypto.Cipher.Blowfish",)),
    "des": Absent("Crypto.Cipher.DES in crypton, by Ian Lynagh, from the package Crypto, which says that it is under BSD", "crypton", r"(DES|TripleDES)\.o", (b"Crypto.Cipher.DES", b"Crypto.Cipher.TripleDES")),
    "twofish": Absent("Crypto.Cipher.Twofish in crypton, after a file of Go's library for cryptography", "crypton", r"Twofish\.o", (b"Crypto.Cipher.Twofish",)),
    "whirlpool": Absent("Whirlpool in crypton, by Paulo S.L.M. Barreto and Vincent Rijmen, whose file grants nothing", "crypton", r"crypton_whirlpool\.o", (bytes.fromhex("d83078c0186018182646af05238c2323"),)),
    "bcrypt-pbkdf": Absent("Crypto.KDF.BCryptPBKDF in crypton, by its own words a port of OpenBSD's function", "crypton", r"BCryptPBKDF\.o", (b"Crypto.KDF.BCryptPBKDF",)),
    "rc4": Absent("RC4 in crypton, whose first implementation is by Peter White, as its files say", "crypton", r"(RC4|crypton_rc4)\.o", (b"Crypto.Cipher.RC4",)),
    "acklam-invnorm": Absent("the inverse of the normal distribution in QuickCheck (Test.QuickCheck.Test), after Peter Acklam's algorithm, whose page asks for credit", "QuickCheck", r"Test\.o",
                             (b"Test.QuickCheck.Test", struct.pack("<d", -3.969683028665376e+01))),
    "ryu-modules": Absent("the modules after Ulf Adams's reference implementation of Ryu in GHC's bytestring, of which NOTICE.md says that they are not in the program", "bytestring",
                          r"(RealFloat|D2S|F2S|TableGenerator)\.o", (b"Data.ByteString.Builder.RealFloat",), "all", r"DataziByteStringziBuilderziRealFloat"),
    "ryu": Absent("the tables of Ulf Adams's reference implementation of Ryu in GHC's bytestring", "bytestring", None,
                  (struct.pack("<2Q", 0x0800000000000001, 0x0666666666666667), struct.pack("<2Q", 0x999999999999999a, 0x1999999999999999)), "macos"),
    "king-graph": Absent("Data.Graph in GHC's containers, with functions as in the thesis of David King, whose author keeps the rights", "containers", r"Graph\.o", (b"Data.Graph",)),
    "tiger": Absent("the hash function Tiger in crypton, whose C writes its rounds as other implementations do", "crypton", r"(crypton_tiger|Tiger)\.o", (b"Crypto.Hash.Tiger",)),
    "prim-ref": Absent("Data.Primitive.PrimVar in primitive, after a library of Edward Kmett that is not published under that name", "primitive", r"PrimVar\.o", (b"Data.Primitive.PrimVar",)),
    "macfuse-procfs": Absent("the report of a process's memory for macOS in GHC's runtime system (rts/ReportMemoryMap.c), inspired by a file of MacFUSE that is under the GPL", "rts", None, (b"%8zuK %c%c%c/%c%c%c",)),
    "c2hs-loader": Absent("System.Posix.DynamicLinker in GHC's unix, derived from a module of c2hs", "unix", r"(DynamicLinker|Prim|Module)\.o", (b"System.Posix.DynamicLinker",)),
}

# Files that hold a holder's statement and need no extract: name, where it applies, pattern of the path, and why. The rules
# with `by_name` go by the name of a directory at the top of a package, or by a file's ending. A name proves nothing: the
# check does not apply them to a file that a library of the package compiles (scan.compiled).
Exclusion = collections.namedtuple("Exclusion", "name on path why by_name")
Exclusion.__new__.__defaults__ = (False,)
EXCLUDED = (
    Exclusion("licence files", "all", r"(?i)(licen[cs]e|copying|notice)[^/]*", "shipped whole, beside the extract"),
    Exclusion("texts of works", "ghc-internal", r"tools/ucd2haskell/LICENSE", "shipped whole for the work unicode-data-ghc"),
    Exclusion("texts of works", "rts", r"linker/ELFRelocs/LICENSE-LLVM\.TXT", "shipped whole for the work llvm-elf-relocations"),
    Exclusion("absent works", "text", r"simdutf/.*", "simdutf in ABSENT, which every build and check look for"),
    Exclusion("Cabal files", "hackage", r"[^/]+\.cabal", "shipped beside the archive, in sources/packages/"),
    Exclusion("documentation", "all", r"(?i)(docs?|images)/.*|(.*/)?[^/]*\.(md|markdown|rst|txt|html|png|svg)", "not in the program", True),
    Exclusion("tests and examples", "all", r"(?i)(tests?|testsuite|bench|benchmarks?|benchlib|examples?|fuzz|compat-tests|src-test|util)/.*", "not in the program", True),
    Exclusion("build system", "all", r"(.*/)?(configure|configure\.ac|aclocal\.m4|config\.(guess|sub|rpath)|install-sh|Makefile|Setup\.l?hs|[^/]*\.m4|[^/]*\.mk)", "does not enter the program"),
    Exclusion("compressed files", "all", r".*\.(gz|xz|bz2|zip)", "a cache of a benchmark, and GHC's copy of GMP's source; the build takes that GMP out of the library and links its own"),
    Exclusion("time zone tables", "tzdata", r"tzdata/[^/]+\.tab", "the work time-zone-database"),
)
