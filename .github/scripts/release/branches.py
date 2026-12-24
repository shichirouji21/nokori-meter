"""Finds the one kind of jump that a linker of Apple is known to link wrongly, in everything that it was given.

Apple's ld-1267 (seen in December 2026 with clang 21.0.0) loses the offset of a 1-byte branch into another symbol: it
leads to the beginning of that symbol instead of into it. The program links without a word and computes wrongly. GMP's
assembly for x86-64 has two such branches, in mpn_add_nc and mpn_sub_nc. build.py therefore builds GMP from C for Intel
Macs, and lets this file look at every object that the linker's map names, whoever it belongs to.

What it shows: none of these objects has a relocation X86_64_RELOC_BRANCH with a length of one byte. What it does not
show: that the linker has no other fault. An object that is not there or cannot be read ends the build; it is not
counted as one without a finding."""

import os
import re
import struct

import inventory
from common import Refused, require

BRANCH, ONE_BYTE = 2, 0  # X86_64_RELOC_BRANCH, and r_length for one byte


def members(data):
    """The (name, bytes) of an archive in the forms of BSD and GNU, without its tables."""
    require(data[:8] == b"!<arch>\n", "it is no archive")
    at, names = 8, b""
    while at < len(data):
        head = data[at:at + 60]
        require(len(head) == 60 and head[58:] == b"`\n" and head[48:58].strip().isdigit(), "a member's header is broken")
        name, size = head[:16].decode("ascii", "replace").rstrip(), int(head[48:58])
        body = data[at + 60:at + 60 + size]
        require(len(body) == size, "a member is cut short")
        at += 60 + size + size % 2
        if name.startswith("#1/"):
            long = int(name[3:])
            name, body = body[:long].rstrip(b"\0").decode("utf-8", "replace"), body[long:]
        elif name == "//":
            names = body
            continue
        elif re.fullmatch(r"/\d+", name):
            name = names[int(name[1:]):].split(b"\n", 1)[0].decode("utf-8", "replace")
        if name in ("/", "/SYM64/") or name.startswith("__.SYMDEF"):
            continue
        yield name.rstrip("/"), body


def short_branches(data):
    """The places of 1-byte branches to other symbols or sections in an object file for Intel Macs."""
    magic, cpu, _sub, kind, count, _size, _flags, _ = struct.unpack_from("<8I", data)
    require((magic, cpu, kind) == (0xFEEDFACF, 0x01000007, 1), "it is no object file for an Intel Mac")
    at, found, sections = 32, [], 0
    for _ in range(count):
        command, size = struct.unpack_from("<2I", data, at)
        require(size >= 8 and at + size <= len(data), "a load command is broken")
        if command == 0x19:  # LC_SEGMENT_64
            number, = struct.unpack_from("<I", data, at + 64)
            for i in range(number):
                section = at + 72 + 80 * i
                name = data[section:section + 16].rstrip(b"\0").decode("ascii", "replace")
                first, relocations = struct.unpack_from("<2I", data, section + 56)
                sections += 1
                for r in range(relocations):
                    address, about = struct.unpack_from("<2I", data, first + 8 * r)
                    require(address < 0x80000000, "a relocation has a form that Intel objects do not have")
                    if (about >> 28, about >> 25 & 3) == (BRANCH, ONE_BYTE):
                        found.append("%s+%#x" % (name, address))
        at += size
    require(sections, "it has no section")
    return found


def objects(path):
    with open(path, "rb") as f:
        data = f.read()
    return list(members(data)) if data[:8] == b"!<arch>\n" else [("", data)]


def check(map_text):
    """How many objects of how many files were looked at. Refused when one has such a branch, or cannot be looked at."""
    files = sorted(f for f in inventory.linked_files(map_text, True) if not inventory.MACOS_STUBS.search(f))
    require(files, "the linker's map names no object file")
    looked, wrong = 0, []
    for path in files:
        try:
            held = objects(path)
            require(held, "it is empty")
            for name, data in held:
                wrong += ["%s%s at %s" % (path, "(%s)" % name if name else "", place) for place in short_branches(data)]
                looked += 1
        except (OSError, struct.error, ValueError, Refused) as e:
            raise Refused("%s was linked and cannot be looked at for branches of one byte: %s" % (path, e))
    require(not wrong, "%d branches of one byte lead into another symbol; Apple's linker may lose where:\n%s" % (len(wrong), "\n".join(wrong[:20])))
    return looked, len(files)
