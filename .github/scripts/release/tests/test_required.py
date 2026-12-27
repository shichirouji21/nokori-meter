"""The words that every archive has to have (REQUIRED in verify.py), one obligation at a time. The obligations are written
down here once more, by hand: when a word is taken out of the list there, the archive without it passes, and this fails."""

import ast
import glob
import os
import re
import tempfile
import unittest
from unittest import mock

import controls
import lock
import package
import verify
from common import TARGETS, Refused, read_text, write_text

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MIT = "Permission is hereby granted, free of charge"
CRYPTON, BYTESTRING = "in crypton-1.0.6\tno licence stated by the origin; distributed by crypton under BSD-3-Clause", "in bytestring-0.12.2.0\tits origin says: Released under GPLv3; distributed by bytestring under BSD-3-Clause"

# {obligation: [(file, words)]}
EVERYWHERE = {
    "the origin of the xxHash table": [("works/FARSH/LICENSE", "2015-16 Bulat Ziganshin"), ("works/FARSH/LICENSE", MIT),
                                      ("COMPONENTS.tsv", "FARSH\td74ef3a\tMIT"), ("NOTICE.md", "FARSH")],
    "the source GHC copies into the runtime": [("works/ghc-utils-fs/" + f + ".txt", "Tamar Christina 2018-2019") for f in ("fs.c", "fs.h")],
    "the GMP that is inside is named, with its licence": [("COMPONENTS.tsv", "gmp\t6.3.0\tLGPL-3.0-or-later or GPL-2.0-or-later"), ("NOTICE.md", "GMP is under the LGPL")],
    "the LGPL and the GPL to which it adds are there": [("gmp/COPYING.LESSERv3", w) for w in ("GNU LESSER GENERAL PUBLIC LICENSE", "Version 3, 29 June 2007", "Combined Works")]
        + [("gmp/COPYINGv3", w) for w in ("GNU GENERAL PUBLIC LICENSE", "Version 3, 29 June 2007")] + [("gmp/COPYINGv2", w) for w in ("GNU GENERAL PUBLIC LICENSE", "Version 2, June 1991")],
    "somebody can link with another GMP": [("NOTICE.md", "RELINKING.md")] + [("RELINKING.md", w) for w in ("LGPL, version 3 or later", "gmp-6.3.0.tar.xz", "build.py build", "libexec/nokori-meter/nokori")],
    "the public suffix list is named, with its licence": [("COMPONENTS.tsv", "public-suffix-list\tas in http-client-0.7.19\tMPL-2.0"), ("NOTICE.md", "contains Mozilla's Public Suffix List, under the Mozilla Public License 2.0"),
                                                          ("works/public-suffix-list/LICENSE", "Mozilla Public License Version 2.0")],
    "the list's source is there, and where it is from": [("NOTICE.md", w) for w in ("from the unmodified list on 2015-04-29", "sources/public-suffix-list/effective_tld_names.dat", "a0b418c12ff3c9878f21bff92bb174c239a9cfe3")]
        + [("sources/public-suffix-list/effective_tld_names.dat", w) for w in ("subject to the terms of the Mozilla Public", "===BEGIN ICANN DOMAINS===")],
    "nothing limits anybody's rights in the list": [("NOTICE.md", "does not limit your rights in it")],
    "the code that reads the list": [("COMPONENTS.tsv", "publicsuffixlist\t0.1\tBSD3"), ("works/publicsuffixlist/LICENSE", "Myles C. Maxfield")],
    "the certificates": [("COMPONENTS.tsv", "mozilla-ca-certificates\t2026-12-03\tMPL-2.0"), ("COMPONENTS.tsv", "this is the copy in the repository of the Public Suffix List"), ("NOTICE.md", "Mozilla's list of root certificates"), ("NOTICE.md", "it names its licence and the file of Mozilla that it was made from"),
                         ("mozilla-ca-certificates/LICENSE", "Mozilla Public License Version 2.0")],
    "where the texts of GHC's libraries were read": [("NOTICE.md", "ghc-9.10.3-src.tar.xz")],
    "what is known about the portable AES": [("COMPONENTS.tsv", "aes-tutorial\t" + CRYPTON), ("COMPONENTS.tsv", "a tutorial on progressive-coding.com")]
        + [("NOTICE.md", w) for w in ("http://www.progressive-coding.com/tutorial.php?id=0", "names no licence", "crypton distributes")],
    "what is known about the work-stealing queue": [("COMPONENTS.tsv", "deque-ppopp13\tin ghc-9.10.3\tno software licence stated by the origin, which says Copyright 2013 ACM; distributed by GHC under BSD-3-Clause")]
        + [("NOTICE.md", w) for w in ("This implementation closely follows the C11 implementation presented in", "Correct and Efficient Work-Stealing for Weak Memory Models", "https://doi.org/10.1145/2442516.2442524",
                                      "Copyright \u00a9 2013 ACM", "states no software licence", "GHC distributes the file under its own licence")],
    "what is known about itoa.c": [("COMPONENTS.tsv", "itoa-0.4\t" + BYTESTRING), ("COMPONENTS.tsv", "inspired by http://www.jb.man.ac.uk/~slowe/cpp/itoa.html")]
        + [("NOTICE.md", w) for w in ('"inspired by: http://www.jb.man.ac.uk/~slowe/cpp/itoa.html"', "Written by Luk\u00e1s Chmela", "Released under GPLv3", "https://github.com/meiersi/system-io-write",
                                      "bytestring distributes the file under its own licence")],
    "nokori's own licence": [("nokori-meter/LICENSE", "MIT License"), ("nokori-meter/LICENSE", "shichirouji21")],
    "GHC's libraries have their own licences": [("ghc/%s/LICENSE" % n, w) for n, w in (("bytestring-0.12.2.0", "Don Stewart"), ("bytestring-0.12.2.0", "Duncan Coutts"), ("text-2.1.3", "Tom Harper"),
                                                ("filepath-1.5.4.0", "Neil Mitchell"), ("parsec-3.1.18.0", "Daan Leijen"), ("rts-1.0.2", "The Glasgow Haskell Compiler License"))],
    "the generators whose templates are inside": [("haskell/%s/LICENSE" % n, "Simon Marlow") for n in ("alex-3.5.4.2", "happy-2.2", "happy-lib-2.2")]
        + [("NOTICE.md", w) for w in ("except for the parser generators alex, happy and happy-lib", "to which happy's applies")],
    "holders who are named in the sources only": [(p + "/NOTICES-IN-SOURCE.txt", w) for p, words in (
        ("ghc/rts-1.0.2", ("(c) The GHC Team, 1998-2008", "Lennart Augustsson", "Galois Connections")), ("ghc/bytestring-0.12.2.0", ("Koz Ross 2021", "Lawrence Wu")),
        ("haskell/crypton-1.0.6", ("Google Inc.", "Cryptography Research, Inc.", "The Android Open Source Project", "Samuel Neves", "Public domain by Andrew M.")),
        ("haskell/http-client-0.7.19", ("Warrick Gray", "Redistributions in binary form must reproduce")), ("haskell/unix-time-0.4.17", ("The FreeBSD Foundation", "Nexenta Systems", "Kungliga Tekniska")),
        ("haskell/streaming-commons-0.2.3.1", ("hoehrmann.de",)), ("haskell/hashable-1.5.1.0", ("Yann Collet",))) for w in words],
    "works inside of packages, each with its holder": [("works/" + f, w) for f, w in (
        ("openexr-half/LICENSE", "Copyright (c) 2002, Industrial Light & Magic, a division of Lucas"), ("openexr-half/LICENSE", "Neither the name of Industrial Light & Magic"),
        ("saarinen-keccak/LICENSE", "Markku-Juhani O. Saarinen"), ("saarinen-keccak/LICENSE", MIT), ("cai-utf8/LICENSE", "Yibo Cai"), ("cai-utf8/LICENSE", MIT),
        ("chacha-merged/LICENSE", "D. J. Bernstein"), ("chacha-merged/LICENSE", "Public domain"), ("decaf/LICENSE.txt", "Cryptography Research, Inc."), ("decaf/LICENSE.txt", MIT),
        ("hoehrmann-utf8/LICENSE", "Bjoern Hoehrmann"), ("hoehrmann-utf8/LICENSE", MIT), ("time-zone-database/LICENSE", "public domain"), ("filepath-1.4.2.2/LICENSE", "Neil Mitchell"),
        ("musl-strndup/COPYRIGHT", "Rich Felker"), ("xxHash/LICENSE", "Yann Collet"), ("md5-plumb/LICENSE", "Colin Plumb"), ("singletons/LICENSE", "Richard Eisenberg"), ("lens/LICENSE", "Edward Kmett"),
        ("unicode-character-database/LICENSE", "UNICODE LICENSE V3"), ("unicode-character-database/LICENSE", "1991-2023 Unicode, Inc."), ("unicode-data-ghc/LICENSE", "Composewell"),
        ("bsd-execvp/LICENSE", "Regents of the University of California"), ("cc0/LICENSE", "CC0 1.0 Universal"))],
}
LINUX = {
    "the foreign function library's shared and target grants": [("works/libffi/" + f + ".txt", w) for f, w in (
        ("src/prep_cif.c", "Oracle and/or its affiliates"), ("src/closures.c", "Plausible Labs"), ("include/ffi_common.h", "Free Software Foundation"),
        ("src/aarch64/internal.h", "Permission is hereby granted"), ("src/x86/ffiw64.c", "Permission is hereby granted"))],
    "the library routines with their own terms": [("works/musl/NOTICES.txt", w) for w in (
        "2001-2009 Ville Laurikari", "Redistributions in binary form must reproduce", "1993 by Sun Microsystems", "2012-2020, Arm Limited")],
    "GCC arithmetic routines and their compiled combination permission": [("works/gcc-soft-fp/COPYING.LIB", "Version 2.1, February 1999"),
        ("works/gcc-soft-fp/soft-fp.h.txt", "permission to link the compiled version"), ("works/gcc-soft-fp/longlong.h.txt", "permission to link the compiled version")],
    "what is known about the tables after Ryu's reference code": [("COMPONENTS.tsv", "ryu\tin bytestring-0.12.2.0\tApache-2.0 or BSL-1.0"), ("NOTICE.md", "the reference implementation by Ulf Adams, https://github.com/ulfjack/ryu"),
                                                                  ("NOTICE.md", "The tables are in this program. The modules are not.")],
    "both licences that Ryu's reference code offers, and its holder": [("works/ryu/" + f, w) for f, w in (
        ("COPYRIGHT", "Copyright 2018 Ulf Adams"), ("LICENSE-Apache2", "Apache License"), ("LICENSE-Apache2", "Version 2.0, January 2004"), ("LICENSE-Boost", "Boost Software License - Version 1.0"))],
    "the C library, and what GHC and the C compiler add on Linux": [("works/" + f, w) for f, w in (
        ("musl/COPYRIGHT", "Rich Felker"), ("musl/COPYRIGHT", "MIT license"), ("libffi/LICENSE", "libffi"), ("libffi/LICENSE", "Anthony Green"), ("dlmalloc/LICENSE", "Doug Lea"),
        ("llvm-elf-relocations/LICENSE", "University of Illinois"), ("gcc-runtime/COPYING.RUNTIME", "GCC RUNTIME LIBRARY EXCEPTION"),
        ("gcc-runtime/COPYING3", "GNU GENERAL PUBLIC LICENSE"), ("gcc-runtime/COPYING3", "Version 3, 29 June 2007"))],
}
ARM = {"the conditional cache call is separate from the implementation": [
    ("works/gcc-config/aarch64.h.txt", "2009-2025 Free Software Foundation"), ("COMPONENTS.tsv", "gcc-config\t15.2.0\tGPL-3.0-or-later"),
    ("COMPONENTS.tsv", "this header does not state the runtime exception")]}
X64 = {"what is known about gfmul_pclmuldq": [("COMPONENTS.tsv", "intel-gfmul\t" + CRYPTON), ("COMPONENTS.tsv", "figure 5 of Intel's paper 323640"), ("NOTICE.md", "Intel's paper 323640"), ("NOTICE.md", "grants no licence")],
       "what is known about popcount16": [("COMPONENTS.tsv", "popcount-article\tin text-2.1.3\tits origin says: CC BY-SA 3.0; distributed by text under BSD-2-Clause")]
           + [("NOTICE.md", w) for w in ("Taken from https://en.wikipedia.org/wiki/Hamming_weight", "oldid=1007903004", "Wikipedia gave its text of that time under CC BY-SA 3.0, https://creativecommons.org/licenses/by-sa/3.0/",
                                         "text distributes the file under its own licence")]}
MAC = {"what is known about the clock of macOS": [("COMPONENTS.tsv", "mach-clock\tin hourglass-0.2.12\tits origin says: CC BY-SA 3.0; distributed by hourglass under BSD3")]
           + [("NOTICE.md", w) for w in ("user jbenet, https://stackoverflow.com/a/6725161", "Stack Overflow gives the answer under CC BY-SA 3.0, https://creativecommons.org/licenses/by-sa/3.0/", "hourglass distributes the file under its own licence")]}

smooth = lambda text: re.sub(r"\s+", " ", text)


def obligations(target):
    return dict(EVERYWHERE, **(LINUX if target != "macos-arm64" else {}), **(ARM if target == "linux-arm64" else {}), **(X64 if target == "linux-x64" else {}), **(MAC if target == "macos-arm64" else {}))


class Required(unittest.TestCase):
    def archive(self, tree, target, without=None):
        """The two texts that are written here are the real ones, the others the words alone."""
        held = {"NOTICE.md": smooth(package.notice("1.0.1", target)), "RELINKING.md": smooth(package.relinking())}
        for file, words in (x for held_by in obligations(target).values() for x in held_by):
            if file not in ("NOTICE.md", "RELINKING.md"):
                held[file] = held.get(file, "") + " | " + smooth(words)
        if without:
            file, words = without
            self.assertIn(smooth(words), held[file])
            held[file] = held[file].replace(smooth(words), "")
        for file, text in held.items():
            write_text(os.path.join(tree, "licenses", file), text)

    def test_an_archive_without_the_words_of_an_obligation_is_refused(self):
        with mock.patch.object(lock, "read_lock", lambda *_a: []), tempfile.TemporaryDirectory() as d:
            for target in TARGETS:
                # With all of them it is accepted, so nothing is asked for that no obligation here names.
                self.archive(os.path.join(d, target), target)
                verify.check_required(os.path.join(d, target), target)
                for obligation, held_by in obligations(target).items():
                    for number, (file, words) in enumerate(held_by):
                        with self.subTest(target=target, obligation=obligation, words=words):
                            tree = os.path.join(d, "without")
                            self.archive(tree, target, (file, words))
                            with self.assertRaises(Refused) as e:
                                verify.check_required(tree, target)
                            self.assertIn("licenses/%s does not have the words" % file, str(e.exception))
                            self.assertIn(repr(words)[1:-1], str(e.exception))

    def notice_control(self, target, name, refused=None):
        """Use the production mutations and runners with a genuine notice and the other required files."""
        with mock.patch.object(lock, "read_lock", return_value=[]), tempfile.TemporaryDirectory() as d:
            tree = os.path.join(d, "good")
            self.archive(tree, target)
            write_text(os.path.join(tree, "licenses/NOTICE.md"), package.notice("1.1.0", target))

            def check(path):
                if path == tree or refused is None:
                    verify.check_required(path, target)
                elif refused:
                    raise refused

            expected = mock.Mock(target=target, check=check)
            planted = [fault for fault in controls.planted(target) if fault[0] == name]
            notices = [fault for fault in controls.notice_faults(target) if fault[0] == name]
            with mock.patch.object(controls, "planted", return_value=planted), mock.patch.object(controls, "notice_faults", return_value=notices), \
                    mock.patch.object(controls, "forgotten", return_value=[]):
                self.assertEqual(controls.run_controls(tree, d, target, check, expected), [name])

    def test_both_notice_controls_ignore_the_order_of_missing_obligations(self):
        for target in TARGETS:
            for name in ("an empty notice", "no notice of the suffix list"):
                words = verify.REQUIRED["NOTICE.md"]
                for order in (words, tuple(reversed(words))):
                    with self.subTest(target=target, name=name, first=order[0]), mock.patch.dict(verify.REQUIRED, {"NOTICE.md": order}):
                        self.notice_control(target, name)

    def test_a_notice_control_needs_the_specific_refusal_even_when_the_message_looks_right(self):
        for name, phrase in (("an empty notice", "except for the parser generators alex, happy and happy-lib"),
                             ("no notice of the suffix list", "contains Mozilla's Public Suffix List, under the Mozilla Public License 2.0")):
            right = verify.MissingWords("NOTICE.md", [phrase])
            self.assertEqual(str(right), "licenses/NOTICE.md does not have the words %r" % [phrase])
            right.args = ("a different rendering",)
            self.notice_control("linux-x64", name, right)
            for wrong in (Refused("licenses/NOTICE.md does not have the words %r" % [phrase]),
                          Refused("required, and not there: licenses/NOTICE.md"),
                          verify.MissingWords("RELINKING.md", [phrase]), verify.MissingWords("NOTICE.md", ["FARSH"]),
                          verify.MissingWords("NOTICE.md", [phrase + " extra"]), verify.MissingWords("NOTICE.md", [phrase[:-1]])):
                with self.subTest(name=name, wrong=wrong), self.assertRaisesRegex(Refused, "was refused for another reason"):
                    self.notice_control("linux-x64", name, wrong)
            with self.assertRaisesRegex(Refused, "was accepted"):
                self.notice_control("linux-x64", name, False)

    def test_words_in_one_row_do_not_stand_for_another_row(self):
        with mock.patch.object(lock, "read_lock", lambda *_a: []), tempfile.TemporaryDirectory() as d:
            for name in ("aes-tutorial", "intel-gfmul"):
                self.archive(d, "linux-x64")
                path = os.path.join(d, "licenses/COMPONENTS.tsv")
                write_text(path, read_text(path).replace(name + " " + smooth(CRYPTON), name + " in crypton-1.0.6 BSD-3-Clause"))
                with self.subTest(name), self.assertRaises(Refused) as e:
                    verify.check_required(d, "linux-x64")
                self.assertIn(name, str(e.exception))

    def test_a_licence_of_every_package_is_required(self):
        with tempfile.TemporaryDirectory() as d:
            self.archive(d, "macos-arm64")
            with self.assertRaises(Refused) as e:
                verify.check_required(d, "macos-arm64")
            self.assertIn("required, and not there: a licence of ", str(e.exception))


class Keys(unittest.TestCase):
    def twice(self, text):
        """Keys that stand twice in one table. Python keeps the last and says nothing."""
        found = []
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Dict):
                keys = [ast.dump(k) for k in node.keys if k is not None]
                found += sorted({k for k in keys if keys.count(k) > 1})
        return found

    def test_no_table_has_a_key_twice(self):
        self.assertEqual(self.twice("x = {'a': 1, 'b': {'c': 1, 'c': 2}}"), ["Constant(value='c')"])
        files = glob.glob(os.path.join(HERE, "*.py")) + glob.glob(os.path.join(HERE, "tests", "*.py"))
        self.assertGreater(len(files), 40)
        for path in files:
            self.assertEqual(self.twice(read_text(path)), [], path)


if __name__ == "__main__":
    unittest.main()
