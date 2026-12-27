"""Cross-check the native notice inventory against the sources, separately from the writer and its mapping.

This check runs on the building runner and in collection. The packaged files must match these expectations
byte for byte (notices.differences). Cover both CPUs when headers, generated sources or individual routines
cannot be identified reliably from a stripped executable.
"""

import re

import pins
from common import require, sha256_bytes


# Source lines in musl 1.2.5. The writer finds comments by their contents instead.
MUSL_PREFIXES = (
    ("complex", 16, "catan.c catanf.c catanl.c"),
    ("complex", 26, "__cexp.c __cexpf.c ccosh.c ccoshf.c cexp.c cexpf.c csinh.c csinhf.c csqrt.c csqrtf.c ctanh.c ctanhf.c"),
    ("math", 4, "exp2f_data.h exp_data.h log2_data.h log2f_data.h log_data.h logf_data.h pow_data.h powf.c powf_data.h"),
    ("math", 6, "exp.c exp2.c exp2f.c exp2f_data.c exp_data.c expf.c log.c log2.c log2_data.c log2f.c log2f_data.c "
                "log_data.c logf.c logf_data.c pow.c pow_data.c powf_data.c"),
    ("math", 10, "__tan.c"),
    ("math", 11, "__cos.c __rem_pio2_large.c __sin.c acos.c asin.c atan.c cos.c erf.c expm1.c j0.c j1.c jn.c "
                 "log10.c log10f.c log1p.c log1pf.c scalb.c sin.c sincos.c tan.c"),
    ("math", 12, "__tanl.c atan2.c lgamma_r.c"),
    ("math", 13, "__cosl.c __rem_pio2.c __sinl.c cbrt.c"),
    ("math", 14, "__rem_pio2l.c __tandf.c acosf.c asinf.c atan2f.c atanf.c erff.c expm1f.c j0f.c j1f.c jnf.c lgammaf_r.c scalbf.c"),
    ("math", 15, "__cosdf.c __rem_pio2f.c __sindf.c acosl.c asinl.c atanl.c cbrtf.c cosf.c sincosf.c sinf.c tanf.c"),
    ("math", 16, "__polevll.c atan2l.c cbrtl.c expl.c expm1l.c log10l.c log1pl.c log2l.c logl.c powl.c tgammal.c"),
    ("math", 26, "erfl.c exp2l.c fmaf.c fmal.c lgammal.c"),
    ("setjmp/x86_64", 1, "longjmp.s setjmp.s"),
    ("thread/x86_64", 1, "__set_thread_area.s __unmapself.s"),
    ("string/aarch64", 6, "memcpy.S memset.S"),
    ("misc", 3, "fmtmsg.c"),
    ("regex", 30, "regcomp.c regexec.c tre-mem.c tre.h"),
)

MUSL_LINES = {
    "arch/x86_64/bits/stat.h": ((1, 2),),
    "src/crypt/crypt_blowfish.c": ((1, 3), (5, 48)),
    "src/crypt/crypt_des.c": ((1, 16), (18, 54)),
    "src/crypt/crypt_md5.c": ((1, 8), (12, 12), (155, 179)),
    "src/crypt/crypt_sha256.c": ((1, 9), (16, 16)),
    "src/crypt/crypt_sha512.c": ((1, 9), (16, 16)),
    "src/regex/regerror.c": ((9, 10),),
    "src/stdlib/qsort.c": ((1, 20), (22, 22)),
}
for directory, end, names in MUSL_PREFIXES:
    for name in names.split():
        MUSL_LINES["src/%s/%s" % (directory, name)] = ((1, end),)

MUSL_NOTICE_SHA = "84878f08a6d41ce1ff94cbd54dde6be4e46dc30c42b583ca10491fc8b4846a65"


def musl_text(files):
    records = []
    for path, spans in sorted(MUSL_LINES.items()):
        require(path in files, "musl source missing " + path)
        lines = files[path].splitlines(True)
        body = b"".join(b"".join(lines[lo - 1:hi]) for lo, hi in spans)
        records.append(b"@@ " + path.encode("ascii") + b"\n" + body + b"\n")
    data = b"".join(records)
    require(sha256_bytes(data) == MUSL_NOTICE_SHA, "the terms in musl have changed")
    return data


def opening(data, path):
    """Through the end of the grant. GCC sometimes puts comments before the copyright block."""
    mark = re.search(rb"Copyright|Permission is hereby granted|\(c\) Tamar Christina", data)
    end = data.find(b"*/\n", mark.start()) if mark else -1
    require(data.startswith(b"/*") and end >= 0, "no complete source notice in " + path)
    return data[:end + 3]


def check_cache_definition(header, runtime, implementation):
    # The machine description supplies the declaration and call. The function itself is in sync-cache.c.
    logical = header.replace(b"\\\n", b" ")
    macros = re.findall(rb"^\s*#\s*(?:define|undef)\s+CLEAR_INSN_CACHE(.*)$", logical, re.M)
    call = b"(beg, end) extern void __aarch64_sync_cache_range (void *, void *); __aarch64_sync_cache_range (beg, end)"
    require([b" ".join(m.split()) for m in macros] == [call]
            and b"#ifdef CLEAR_INSN_CACHE" in runtime and b"CLEAR_INSN_CACHE ((char *) beg, (char *) end);" in runtime
            and b"__aarch64_sync_cache_range (const void *base, const void *end)\n{" in implementation,
            "review the AArch64 cache call and implementation again")


def check_farsh(sources, texts, rows):
    require([(r.version, r.licence, r.place) for r in rows if r.component == "FARSH"] == [("d74ef3a", "MIT", "works/FARSH")],
            "missing or wrong native component FARSH")
    require(texts.get("works/FARSH/LICENSE") == sources.raw("FARSH"), "wrong FARSH text")


def check_sources(sources, target, texts, rows):
    """Require the independent source projection even if a component disappears from the common inventory."""
    def need(key, data):
        require(texts.get("works/" + key) == data, "missing or wrong native source notice for " + key)

    def component(name, version, licence):
        seen = [(r.version, r.licence, r.place) for r in rows if r.component == name]
        require(seen == [(version, licence, "works/" + name)], "missing or wrong native component " + name)

    xx = sources.text("ghc:rts/xxhash.h")
    require(b"taken directly from FARSH" in xx and xx == sources.text("hackage/hashable-1.5.1.0:xxHash-0.8.3/xxhash.h"),
            "review the origin of the xxHash table again")
    component("ghc-utils-fs", "in ghc-9.10.3", "BSD-3-Clause")
    need("ghc-utils-fs/LICENSE", sources.text("ghc:LICENSE"))
    for name in ("fs.h", "fs.c"):
        need("ghc-utils-fs/" + name + ".txt", opening(sources.text("ghc:utils/fs/" + name), name))
    if target == "macos-arm64":
        return

    component("libffi", "3.4.6", "MIT")
    ffi = sources.tree("libffi")
    need("libffi/LICENSE", ffi["LICENSE"])
    # Makefile.am, configure.host (AARCH64 and X86_64 LP64). win64.S has no grant. The
    # allocator is separate. Include the optional debug and raw API sources conservatively.
    for path, data in ffi.items():
        if re.fullmatch(r"(?:include/|src/|src/aarch64/|src/x86/)[^/]+(?:\.[chS]|\.h\.in)", path):
            if path in ("src/x86/ffi.c", "src/x86/internal.h", "src/x86/sysv.S", "src/x86/sysv_intel.S",
                        "src/x86/win64_intel.S", "src/aarch64/win64_armasm.S", "src/dlmalloc.c"):
                continue
            if re.search(rb"(?i)copyright|permission is hereby granted", data):
                need("libffi/" + path + ".txt", opening(data, path))

    component("musl", "1.2.5", "MIT with file-specific terms including BSD-2-Clause and Sun notices")
    musl = sources.tree("musl")
    need("musl/COPYRIGHT", musl["COPYRIGHT"])
    texts["works/musl/NOTICES.txt"] = musl_text(musl)
    component("gcc-runtime", "15.2.0", "GPL-3.0-or-later WITH GCC-exception-3.1")
    component("gcc-soft-fp", "15.2.0", "LGPL-2.1-or-later with compiled-combination permission")
    need("gcc-runtime/COPYING3", sources.raw("GCC-COPYING3"))
    need("gcc-runtime/COPYING.RUNTIME", sources.raw("GCC-exception-3.1"))
    need("gcc-soft-fp/COPYING.LIB", sources.raw("gcc/COPYING.LIB"))
    for path in pins.GCC_FILES:
        if path == "COPYING.LIB":
            continue
        data = sources.raw("gcc/" + path)
        text = opening(data, path)
        if b"GCC Runtime Library Exception" in text:
            need("gcc-runtime/" + path + ".txt", text)
        elif b"permission to link the compiled version" in text and b"version 2.1" in text:
            need("gcc-soft-fp/" + path.split("/")[-1] + ".txt", text)
        else:
            require(path == "gcc/config/aarch64/aarch64.h" and b"GNU General Public License" in text, "unreviewed GCC terms in " + path)
            if target == "linux-arm64":
                component("gcc-config", "15.2.0", "GPL-3.0-or-later")
                need("gcc-config/aarch64.h.txt", text)
                need("gcc-config/COPYING3", sources.raw("GCC-COPYING3"))
                check_cache_definition(data, sources.raw("gcc/libgcc/libgcc2.c"), sources.raw("gcc/libgcc/config/aarch64/sync-cache.c"))


def musl_members(files, arch):
    """Eligible stems from musl's Makefile. Alpine removes two x86_64 overrides. The corresponding
    C sources and all other ambiguous basenames are covered by the same conservative notice set."""
    found = set()
    for path in files:
        if path in ("src/string/x86_64/memcpy.s", "src/string/x86_64/memmove.s"):
            continue
        match = re.fullmatch(r"src/(?:[^/]+|malloc/mallocng)/(?:(%s)/)?([^/]+)\.([csS])" % arch, path)
        if match and (match[1] or match[3] == "c"):
            found.add(match[2] + ".lo")
    return found


def gcc_members(arm):
    # libgcc2.c, the reviewed libgcc/soft-fp units and the families generated by config/aarch64/t-lse.
    names = {"_udivdi3", "_umoddi3"}
    if arm:
        names.update(("_clear_cache", "lse-init", "sfp-exceptions", "sync-cache"))
        names.update("addtf3 divtf3 eqtf2 extenddftf2 extendsftf2 fixtfsi fixunstfsi floatsitf floatunsitf getf2 letf2 multf3 subtf3 trunctfdf2 trunctfsf2".split())
        for op in ("cas", "swp", "ldadd", "ldclr", "ldeor", "ldset"):
            sizes = (1, 2, 4, 8, 16) if op == "cas" else (1, 2, 4, 8)
            names.update("%s_%d_%d" % (op, size, mode) for size in sizes for mode in range(1, 6))
    return {n + ".o" for n in names}


def check_members(sources, target, record):
    """Check all archive members taken by GNU ld, including those later stripped. Startup .o files
    are checked separately by path when reading each map. Apple's system libraries are dynamic."""
    if target == "macos-arm64":
        require(record is None, "unexpected Linux native objects on macOS")
        return
    require(isinstance(record, dict) and set(record) == {"nokori", "launcher"}, "missing native object records")
    arm = target == "linux-arm64"
    shared = {"closures.o", "prep_cif.o", "tramp.o", "types.o"}
    ffi = shared | ({"ffi.o", "sysv.o"} if arm else {"ffi64.o", "ffiw64.o", "unix64.o", "win64.o"})
    allowed = {"musl": musl_members(sources.tree("musl"), "aarch64" if arm else "x86_64"), "gcc": gcc_members(arm), "libffi": ffi}
    for part, owners in record.items():
        wanted = {"musl", "gcc"} if part == "launcher" else set(allowed)
        require(isinstance(owners, dict) and set(owners) == wanted, "wrong native object owners for " + part)
        for owner, members in owners.items():
            require(isinstance(members, list) and all(isinstance(m, str) for m in members) and members == sorted(set(members)),
                    "bad native object list for %s in %s" % (owner, part))
            unknown = sorted(set(members) - allowed[owner])
            require(not unknown, "unmapped native member of %s in %s: %s" % (owner, part, ", ".join(unknown[:3])))
        require("__libc_start_main.lo" in owners["musl"], "no musl startup in native objects for " + part)
    require(set(record["nokori"]["libffi"]) == ffi and record["nokori"]["gcc"], "missing native objects of libffi or GCC")
