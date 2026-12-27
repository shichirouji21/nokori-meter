"""Small stand-ins for the upstream sources and for an archive made from them, under the names that the controls use."""

import contextlib
import gzip
import io
import lzma
import os
import tarfile
from unittest import mock

import inventory
import lock
import mapping
import native
import package
import pins
import scan
import sources
import verify
from common import read_text, sha256_bytes, write_text

COMPILER = b"The Glasgow Haskell Compiler License\n\nCopyright 2002, The University Court of the University of Glasgow.\nRedistributions of source code must retain this.\n"
TERMS = " Redistribution and use in source and binary forms are permitted.\n"
MANY = ["n%02d" % n for n in range(30)]  # enough for a table, as scan.py counts
LIST = "// This is a list.\n// ===BEGIN ICANN DOMAINS===\nac\ncom.ac\norg.ac\n*.ck\n!www.ck\nblogspot.co.uk\nco.uk\n" + "".join(n + ".zz\n" for n in MANY)
# By hand: co.uk comes after a name below it and empties its node. The labels in their order, each with its own below it, and a NUL at the end of a name and of a node.
TABLE = "ac\\NULcom\\NUL\\NULorg\\NUL\\NUL\\NULck\\NUL*\\NUL\\NUL\\NULuk\\NULco\\NUL\\NUL\\NULzz\\NUL" + "".join(n + "\\NUL\\NUL" for n in MANY) + "\\NUL\\NULck\\NULwww\\NUL\\NUL\\NUL\\NUL"


def licence(who):
    return ("Copyright (c) 2001, %s\n%s" % (who, TERMS)).encode() + b"All of this is a stand-in for the text of a licence.\n"


def tar(top, files, links=(), other=(), twice=()):
    """An uncompressed archive. `links` are hard links {path: path}, `other` members of a type that is no file."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as t:
        for path, data in list(files.items()) + list(twice):
            data = data.encode() if isinstance(data, str) else data
            m = tarfile.TarInfo("%s/%s" % (top, path))
            m.size = len(data)
            t.addfile(m, io.BytesIO(data))
        for path, kind, to in [(p, tarfile.LNKTYPE, "%s/%s" % (top, q)) for p, q in dict(links).items()] + [(p, tarfile.SYMTYPE, "x") for p in other]:
            m = tarfile.TarInfo("%s/%s" % (top, path))
            m.type, m.linkname = kind, to
            t.addfile(m)
    return out.getvalue()


def cabal(name, version, licence="BSD3", more="license-file: LICENSE\n", library=""):
    return "name: %s\nversion: %s\nlicense: %s\n%s\nlibrary\n  build-depends: base\n%s" % (name, version, licence, more, library)


GHC = {
    "LICENSE": COMPILER,
    "libraries/bytestring/bytestring.cabal": cabal("bytestring", "0.12.2.0", "BSD-3-Clause", "license-file: LICENSE\ncopyright: Copyright (c) Don Stewart 2005\n"),
    "libraries/bytestring/LICENSE": licence("Don Stewart"),
    "libraries/bytestring/tests-too/Real.hs": "-- | (c) Don Stewart 2005\nmodule Real where\n",
    "libraries/ghc-bignum/ghc-bignum.cabal": cabal("ghc-bignum", "1.3"),
    "libraries/ghc-bignum/LICENSE": COMPILER.replace(b"2002", b"2020"),
    "rts/rts.cabal": cabal("rts", "1.0.2", "BSD-3-Clause", ""),
    "rts/Adjustor.c": "/* (c) Someone, 1999 */\nint a;\n",
    "rts/Apply.cmm": "/* ---\n * (c) The GHC Team, 1998-2008\n * --- */\n",
    "rts/Capability.c": "/* ---\n * (c) The GHC Team, 2003-2012\n * --- */\nint c;\n",
    "utils/fs/fs.c": "int f;\n",
}
CLIENT = {
    "http-client.cabal": cabal("http-client", "0.7.19", "MIT", library="  hs-source-dirs: ., publicsuffixlist\n"),
    "LICENSE": licence("Michael Snoyman"),
    "Client.hs": "module Client where\n",
    "publicsuffixlist/Network/PublicSuffixList/DataStructure.hs": "-- DO NOT MODIFY! This file has been automatically generated from the Create.hs script\nserializedDataStructure :: X\nserializedDataStructure = \"%s\"\n" % TABLE,
}
GMP = dict({f: licence("Free Software Foundation") for f in mapping.GMP_TEXTS}, **{"gmp.h": "int g;\n"})
ANSWERS = """lead\thackage/http-client-0.7.19\t./\t1\town\tits own directory
lead\thackage/http-client-0.7.19\tpublicsuffixlist/\t1\twork:publicsuffixlist\tthe modules
lead\thackage/http-client-0.7.19\tpublicsuffixlist/Network/PublicSuffixList/DataStructure.hs\t2\twork:public-suffix-list\tthe table
lead\tghc/rts-1.0.2\t./\t1\town\tC of the GHC team
lead\tghc/rts-1.0.2\tAdjustor.c\t1\tterms\tby Someone
"""
ONLY = ("NOTICE.md", "COMPONENTS.tsv", "RELINKING.md", "works/public-suffix-list/LICENSE", "works/publicsuffixlist/LICENSE", "works/decaf/LICENSE.txt")


@contextlib.contextmanager
def world(directory, ghc=None, client=None, answers=ANSWERS):
    """Yields (the fetched directory, a good unpacked tree, a checkout). Everything that names a source is changed to name
    the stand-ins while it lasts."""
    fetched, tree, checkout = (os.path.join(directory, n) for n in ("fetched", "good", "checkout"))
    held = os.path.join(tree, "licenses/sources")
    os.makedirs(os.path.join(held, "packages"))
    os.makedirs(fetched)
    ghc_files = dict(GHC, **(ghc or {}), **{sources.LIBFFI: gzip.compress(tar("libffi-3.4.6", {"LICENSE": licence("Anthony Green"), "src/x.c": "int x;\n"}))})
    given = {"ghc": ("ghc.tar.xz", lzma.compress(tar("ghc-9.10.3", ghc_files))), "publicsuffixlist-LICENSE": ("code", licence("Myles C. Maxfield")), "effective_tld_names.dat": ("list", LIST.encode()),
             "publicsuffixlist.cabal": ("cabal", cabal("publicsuffixlist", "0.1").encode()),
             "MPL-2.0": ("mpl", b"Mozilla Public License Version 2.0\n" + b"x" * 80), "decaf-LICENSE": ("decaf", b"Cryptography Research, Inc.\nPermission is hereby granted, free of charge, to any person\n"),
             "FARSH": ("farsh", licence("Bulat Ziganshin")), "file-embed": ("file-embed.tar.gz", gzip.compress(tar("file-embed-1", {"LICENSE": licence("Another One")})))}
    pinned = {}
    for key, (name, data) in given.items():
        with open(os.path.join(fetched, name), "wb") as f:
            f.write(data)
        # The address of the list is taken apart for the notice.
        pinned[key] = pins.NoticeSource(name, pins.NOTICE_SOURCES[key].url, sha256_bytes(data), None if ".tar." in name else sources.git_blob(data))
    archive, metadata = gzip.compress(tar("http-client-0.7.19", client or CLIENT)), b"metadata"
    gmp = lzma.compress(tar("gmp-6.3.0", GMP))
    for path, data in (("packages/http-client-0.7.19.tar.gz", archive), ("packages/http-client-0.7.19.cabal", metadata), (pins.GMP_SOURCE, gmp)):
        with open(os.path.join(held, path), "wb") as f:
            f.write(data)
    packages = [lock.Package("http-client", "0.7.19", sha256_bytes(archive), 0, sha256_bytes(metadata), "program")]
    libraries = ("bytestring-0.12.2.0", "ghc-bignum-1.3", "rts-1.0.2")
    write_text(os.path.join(checkout, "LICENSE"), "MIT License\n\nCopyright (c) shichirouji21. All of this is a stand-in.\n")
    write_text(os.path.join(checkout, "src/Main.hs"), "main = pure ()\n")
    write_text(os.path.join(checkout, "app/Main.hs"), "main = pure ()\n")
    write_text(os.path.join(checkout, "cbits/x.c"), "int own;\n")
    write_text(os.path.join(checkout, scan.LAUNCHER), read_text(os.path.join(scan.CHECKOUT, scan.LAUNCHER)))  # the one that is compiled
    works = tuple(w for w in mapping.WORKS if w.name in ("publicsuffixlist", "public-suffix-list", "decaf", "FARSH"))
    # Those without a text of their own point to the one package that is here.
    works += tuple(w._replace(place="haskell/http-client-0.7.19") for w in mapping.WORKS if w.place)
    os.makedirs(os.path.join(tree, "libexec/nokori-meter"))
    for path in (verify.LAUNCHER, verify.BUNDLE, "licenses/BUILD-INFO.json", "licenses/sources/nokori-meter-source.tar.gz", "licenses/sources/release-scripts.tar.gz"):
        write_text(os.path.join(tree, path), "a stand-in")
    with open(os.path.join(tree, verify.PROGRAM), "wb") as f:
        f.write(b"program " + TABLE.replace("\\NUL", "\0").encode().replace(b"\0", b"\xc0\x80") + b" end")
    for path in (verify.LAUNCHER, verify.PROGRAM):
        os.chmod(os.path.join(tree, path), 0o755)
    # This miniature Haskell world has no native sources. test_native and the archive controls cover them.
    with mock.patch.object(native, "check_sources"), mock.patch.multiple(pins, NOTICE_SOURCES=pinned, GHC_LIBRARIES=libraries, GMP_SHA256=sha256_bytes(gmp)), mock.patch.multiple(mapping, WORKS=works, READS={"rts": "the text is the compiler's"}), \
            mock.patch.object(lock, "read_lock", lambda *_a: packages), mock.patch.object(scan, "DISPOSITIONS", os.path.join(directory, "dispositions.tsv")), \
            mock.patch.multiple(verify, REQUIRED={k: verify.REQUIRED[k] for k in ONLY}, REQUIRED_ON_LINUX={}):
        write_text(scan.DISPOSITIONS, "".join("input\t%s\t%s\n" % kv for kv in sorted(scan.inputs(packages, checkout).items())) + answers)
        with open(os.path.join(checkout, "LICENSE"), "rb") as f:
            made = inventory.licence_files("linux-x64", "1.0.1", package.upstream(inventory.Upstream, fetched, held), f.read(), package.notice("1.0.1", "linux-x64"), package.relinking())
        for path, data in made.items():
            path = os.path.join(tree, "licenses", path)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
        yield fetched, tree, checkout
