"""Specific inputs behind the notices that aggregate licence files leave out."""

import os
import tempfile
import unittest
from unittest.mock import Mock

import inventory
import native
import verify
from common import COMMAND, PRODUCT, Refused, sha256_bytes, write_json, write_text

START = "__libc_start_main.lo"
MUSL = {"src/env/__libc_start_main.c": b"", "src/regex/regcomp.c": b"", "src/malloc/mallocng/malloc.c": b"",
        "src/string/x86_64/memcpy.s": b"", "src/thread/x86_64/__unmapself.s": b"", "src/string/aarch64/memcpy.S": b""}


def linked(arm):
    ffi = ["closures.o", "prep_cif.o", "tramp.o", "types.o"]
    ffi += ["ffi.o", "sysv.o"] if arm else ["ffi64.o", "ffiw64.o", "unix64.o", "win64.o"]
    gcc = ["_udivdi3.o", "_umoddi3.o"] + (["cas_16_5.o", "ldadd_8_1.o", "addtf3.o", "sync-cache.o"] if arm else [])
    return {"nokori": {"libffi": sorted(ffi), "gcc": sorted(gcc), "musl": [START, "malloc.lo", "regcomp.lo"]},
            "launcher": {"musl": [START], "gcc": []}}


class Members(unittest.TestCase):
    def info(self, target, record):
        with tempfile.TemporaryDirectory() as tree:
            paths = [verify.PROGRAM, verify.LAUNCHER, verify.BUNDLE]
            for path in paths:
                write_text(os.path.join(tree, path), "test")
            write_json(os.path.join(tree, "licenses/BUILD-INFO.json"), {
                "command": COMMAND, "product": PRODUCT, "version": "1.1.0", "target": target, "state": "candidate",
                "source_sha": "a", "tooling_sha": "b", "sha256": {p: sha256_bytes(b"test") for p in paths},
                "native_objects": record})
            evidence = Mock()
            evidence.tree.return_value = MUSL
            return verify.check_info(tree, target, "1.1.0", "candidate", "a", "b", evidence)

    def test_build_evidence_is_required_on_both_linux_targets(self):
        for target in ("linux-arm64", "linux-x64"):
            self.info(target, linked(target == "linux-arm64"))
            for bad in (None, {}, {"nokori": {}}, [], True, -3, 10**80, float("nan"), float("inf"), -float("inf"), ""):
                with self.subTest(target=target, bad=bad), self.assertRaisesRegex(Refused, "native object"):
                    self.info(target, bad)
        self.info("macos-arm64", None)
        with self.assertRaisesRegex(Refused, "native object"):
            self.info("macos-arm64", linked(True))

    def test_unmapped_input_in_either_program_is_refused_even_beside_known_members(self):
        for arm in (True, False):
            target = "linux-arm64" if arm else "linux-x64"
            for part, kind, obj in (("launcher", "musl", "unknown.lo"), ("launcher", "gcc", "other.o"),
                                    ("nokori", "gcc", "ldset_16_7.o"), ("nokori", "libffi", "ffi64.o" if arm else "sysv.o")):
                record = linked(arm)
                record[part][kind].append(obj)
                record[part][kind].sort()
                with self.subTest(target=target, part=part, member=obj), self.assertRaisesRegex(Refused, "native member"):
                    self.info(target, record)

    def test_bad_evidence_is_never_an_empty_list_of_members(self):
        for bad in (None, {}, "", "a", True, -1, 10**80, float("nan"), float("inf"), -float("inf"), b"\xff", [["a"]], [True],
                    [START, START], ["regcomp.lo", START]):
            record = linked(True)
            record["launcher"]["musl"] = bad
            with self.subTest(value=bad), self.assertRaisesRegex(Refused, "native object"):
                native.check_members(Mock(tree=lambda _: MUSL), "linux-arm64", record)
        for part, kind in (("launcher", "musl"), ("nokori", "gcc"), ("nokori", "libffi")):
            record = linked(False)
            record[part][kind] = []
            with self.assertRaisesRegex(Refused, "native objects"):
                self.info("linux-x64", record)
        record = linked(False)
        record["launcher"]["libffi"] = ["types.o"]
        with self.assertRaisesRegex(Refused, "wrong native object owners"):
            self.info("linux-x64", record)

    def test_both_maps_retain_even_a_member_stripped_later(self):
        table = "gcc\t_umoddi3.o\tstripped\nmusl\t__libc_start_main.lo\t\n"
        for launcher in (False, True):
            seen = inventory.native_objects(table, launcher)
            self.assertEqual(seen["gcc"], ["_umoddi3.o"])
            self.assertEqual(seen["musl"], [START])
            with self.assertRaisesRegex(Refused, "unknown retention"):
                inventory.native_objects(table + "musl\tunknown.lo\tunknown\n", launcher)
        with self.assertRaisesRegex(Refused, "unexpected launcher archive"):
            inventory.native_objects(table + "libffi\ttramp.o\t\n", True)

    def test_target_and_source_boundaries(self):
        self.assertIn("malloc.lo", native.musl_members(MUSL, "aarch64"))
        self.assertIn("memcpy.lo", native.musl_members(MUSL, "aarch64"))
        self.assertNotIn("memcpy.lo", native.musl_members(MUSL, "x86_64"))  # removed by Alpine, no fallback in fixture
        self.assertIn("memcpy.lo", native.musl_members(dict(MUSL, **{"src/string/memcpy.c": b""}), "x86_64"))
        for name in ("_clear_cache.o", "cas_16_5.o", "sfp-exceptions.o", "sync-cache.o", "addtf3.o"):
            self.assertIn(name, native.gcc_members(True))
            self.assertNotIn(name, native.gcc_members(False))
        for name in ("ldclr_16_1.o", "cas_4_6.o", "swp_3_1.o"):
            self.assertNotIn(name, native.gcc_members(True))


class Notices(unittest.TestCase):
    def test_two_grants_in_one_source_and_an_assembly_notice_without_a_holder(self):
        one, two = b"/* Copyright A */", b"/* Copyright B and terms */"
        clause = b"/* Permission is hereby granted */\n"
        self.assertEqual(inventory.musl_notices({"src/math/f.c": one + b"\nint x;\n" + two}),
                         b"@@ src/math/f.c\n" + one + b"\n" + two + b"\n\n")
        self.assertEqual(native.opening(clause + b"code\n", "internal.h"), clause)
        self.assertEqual(native.opening(b"/* Name */\n" + one + b"\ncode", "f.c"), b"/* Name */\n" + one + b"\n")
        for data in (b"", b"/* Copyright", b"/**/\n", b"wrong\n"):
            with self.assertRaisesRegex(Refused, "complete source notice"):
                native.opening(data, "absent")
        with self.assertRaisesRegex(Refused, "musl source missing"):
            native.musl_text({})
        with self.assertRaisesRegex(Refused, "terms in musl have changed"):
            native.musl_text(dict.fromkeys(native.MUSL_LINES, b"/* New */\n"))

    def test_declaration_call_and_runtime_implementation_are_distinct(self):
        macro = (b"#define CLEAR_INSN_CACHE(beg, end) \\\n"
                 b"  extern void __aarch64_sync_cache_range (void *, void *); \\\n"
                 b"  __aarch64_sync_cache_range (beg, end)\n")
        invoke = b"#ifdef CLEAR_INSN_CACHE\n CLEAR_INSN_CACHE ((char *) beg, (char *) end);\n#endif"
        body = b"__aarch64_sync_cache_range (const void *base, const void *end)\n{\n}"
        native.check_cache_definition(macro, invoke, body)
        for args in ((macro + b"#undef CLEAR_INSN_CACHE", invoke, body), (macro * 2, invoke, body),
                     (macro.replace(b"(beg, end)", b"(end, beg)"), invoke, body), (macro, b"", body), (macro, invoke, macro)):
            with self.subTest(args=args), self.assertRaisesRegex(Refused, "cache call"):
                native.check_cache_definition(*args)


class FromMaps(unittest.TestCase):
    def test_only_the_reviewed_linux_libffi_archives_are_eligible(self):
        for arch in ("aarch64", "x86_64"):
            root = "/build/ghc/lib/%s-linux-ghc-9.10.3/rts-1.0.2/" % arch
            for name in ("libCffi.a", "libCffi_thr.a"):
                self.assertEqual(inventory.owner(root + name, False, "/build", {}), ("libffi", "libffi"))
            for name, mac in (("libCffiOther.a", False), ("libCffi.a", True)):
                with self.subTest(name=name, mac=mac), self.assertRaisesRegex(Refused, "nothing owns"):
                    inventory.owner(root + name, mac, "/build", {})

    def test_the_launchers_map_names_each_member_of_the_c_library(self):
        member = "/usr/lib/libc.a(__libc_start_main.lo)"
        text = ("Archive member included to satisfy reference by file (symbol)\n\n" + member + "\n"
                "   /usr/lib/crt1.o (__libc_start_main)\nLinker script and memory map\n"
                "LOAD /usr/lib/crt1.o\nLOAD /usr/lib/libc.a\n"
                " .text.start    0x401000   0x100 " + member + "\n")
        table = inventory.objects_table(text, False, "/build", {"install-plan": []})
        self.assertEqual(inventory.native_objects(table, True), {"musl": [START], "gcc": []})
