# Portable release archives

How the three archives of a release are made, what the checks show, and how to change an input. How a release is done with them, step by step, is in [the release procedure](../../../docs/releasing.md).

| Archive | Runner | Program |
| --- | --- | --- |
| `nokori-meter-vX.Y.Z-macos-arm64.tar.gz` | `macos-15` | links libraries of macOS only |
| `nokori-meter-vX.Y.Z-linux-arm64.tar.gz` | `ubuntu-24.04-arm` | static, against musl |
| `nokori-meter-vX.Y.Z-linux-x64.tar.gz` | `ubuntu-24.04` | static, against musl |

`SHA256SUMS` covers the three. There has been no archive for Macs with an Intel processor since v1.0.1, and the scripts refuse to build, collect or verify one. [The installation guide](../../../docs/installation.md#what-a-release-archive-holds) shows what is in one. The vendors' clients `codex`, `gh` and `claude` are never in an archive: they hold the user's logins.

## How they are built, and why this way

- **One route for all three.** GHC and cabal-install are the official binary distributions, by checksum. A program built by Nix does not run without its store.
- **The Haskell packages are a locked set of sources** (`packages.lock.tsv`), at the versions of the pinned nixpkgs, plus the C sources of zlib, which the Nix package takes from nixpkgs instead. Each source and each revision of its metadata has a checksum. They are fetched first, each at most three times. The build then runs without a network, from a local directory, and cabal's plan must be exactly the lock. Hackage's index is not used.
- **GMP is built from its source and linked statically**, for any CPU of the architecture. GHC's distribution for macOS has a GMP of its own inside `ghc-bignum`, and the linker takes that one whatever else it is given. `build.py` removes it from its private copy of GHC. The source is fetched from the first of four addresses that has the pinned bytes: two mirrors of GNU, then GNU and GMP themselves. The origins come last because in December 2026 some of GitHub's machines could not connect to one or both of them.
- **A launcher names the certificates.** nokori reads them from a file, and the output contract fixes the order: `SSL_CERT_FILE`, `NOKORI_CA_BUNDLE`, the system. The launcher sets the second one when it is unset or empty, like the wrapper of the Nix package, so the program needs no rule of its own for archives. It is compiled because a shell script would need `readlink` from a `PATH` that a status bar may not have.
- **The place of the build is fixed**, `/private/tmp/nokori-meter-build` or `/build`: two of its paths end up in the program.

## Whose code is inside

`COMPONENTS.tsv` and `NOTICE.md` in each archive answer this. They rest on three observations:

1. **What was linked.** Every object in the linker's map must have a known owner, or the build ends (`inventory.py`).
2. **What it came from.** Every package that the program depends on in cabal's plan is listed, linked or not, because GHC copies code of one package into another without a trace in the map. The plan must agree with the lock (`program` or `build`) and with `GHC_LIBRARIES` in `pins.py`.
3. **What was read.** Packages contain code and data of other projects. `scan.py` looks for marks of that in the exact sources: every program package, the generators whose templates end up in a parser, GHC's libraries and runtime system, libffi, GMP, and the sources of this repository. A person reads each lead and writes an answer to it in `dispositions.tsv`. A lead without an answer ends the build, and so does an answer that no longer fits. A work that a person found and no mark shows has an answer for 0 leads, which names its file.

`mapping.py` records each work, its version, its stated licence, the source of the text and what the licence asks for. It also names the works that sit in a linked library but not in the program (`ABSENT`). Every check of an archive looks in the program for a text or a table of each. Every build also looks for their objects in the linker's map, and for one of them for the names of its modules.

Two are not looked for in the map, because the linker takes their objects for other code and then strips them. Only the search in the finished program holds these. One is the report of a process's memory after MacFUSE in GHC's runtime system, by its line of text. The other is, in programs for macOS, the tables of Ryu in `bytestring`: the search looks for two numbers from the head of each of the two inverse tables, and not for the other two tables.

### Where the texts come from

Until v1.0.0 the texts of GHC's libraries were taken from GHC's binary distribution. That installs the compiler's licence for every library, and so the archives of v1.0.0 have the wrong text for 24 of them. The code that wrote the notices also decided whether they were right, so nothing noticed.

Each text comes from the corresponding locked package, GHC source distribution, or upstream input pinned by checksum in `pins.py`. Some origins name a licence only by its name or address and bring no text. Then the text is one pinned copy, and the row says whose: the MPL for the certificates is the copy of the Public Suffix List, CC0 that of BLAKE2, and Unicode's licence that of SPDX.

Two pieces of code read the texts:

- `inventory.py` writes `licenses/`.
- `notices.py` reads the same pinned sources by itself and compares the finished, unpacked archive with them. It does not import the code that writes, not even through another module; a test keeps it so. It also checks the rows of `COMPONENTS.tsv`, that every line of a source that names a holder stands in `NOTICES-IN-SOURCE.txt` or its file falls under a rule in `mapping.py`, and that the shipped Public Suffix List gives the table inside the program.

This runs on the runner that built an archive, and again for all three in the collecting job, which fetches the upstream sources itself.

### Native code, headers and copied data

The link maps show which archive members the linker took. On macOS we check the live symbol list. On Linux we look for sections with a nonzero address and size. Neither tells us exactly which macros expanded or which routines survived inside an object.

For Linux, `observed-objects.tsv` covers the program and `launcher-objects.tsv` covers the launcher. Each archive carries the native member names in `licenses/BUILD-INFO.json`, including members later stripped. `native.py` checks the names against the reviewed source families. It rejects an unknown member, an unreviewed Alpine package build or a file-specific notice missing from the common inventory. The notices cover eligible sources for both Linux CPUs, including some files that a given executable may never use.

- **libffi 3.4.6** comes from GHC's Linux distributions. In GHC's source, `libffi-tarballs/libffi-3.4.6.tar.gz` holds the corresponding sources. `Makefile.am` and `configure.host` select shared files and CPU-specific C and assembly. The x86-64 build includes `ffiw64.c` and `win64.S`. The latter has no grant of its own. The ARM64 header `internal.h` has a grant without a named holder. The notices include the header template before version substitution. macOS supplies its own dynamic libffi.
- **musl 1.2.5-r24** comes from Alpine. `inventory.py` collects complete comments, including the TRE conditions and disclaimer, Sun math terms, Arm data and string credits, and the assembly notices. The check reconstructs the file independently from reviewed source ranges. A second grant may occur well below the opening comment. For example, `src/crypt/crypt_md5.c` has one at lines 155–179.
- **GCC 15.2.0-r2** supplies startup objects and runtime routines. The ordinary runtime files state the GCC runtime exception. The 15 ARM64 soft-fp units and their shared arithmetic headers have the same notice from the copyright line through the end of the comment as `libgcc/soft-fp/soft-fp.h`. That file and `include/longlong.h` give their own permission for compiled combinations under the LGPL. The archive has both notices and GCC's `COPYING.LIB` (version 2.1). `libgcc/config/aarch64/t-lse` builds several object families from `lse.S`. Its copyright and terms match `lse-init.c`.
- **The ARM64 cache call** has a separate entry. `gcc/config/aarch64/aarch64.h` defines `CLEAR_INSN_CACHE` as a declaration and a call. `libgcc/libgcc2.c` calls it conditionally. The function body lives in `libgcc/config/aarch64/sync-cache.c`. Both runtime files state the exception. The configuration header has its own GPL terms and does not state the exception. The archive includes the header's notice. We have no preprocessor trace for the Alpine build.

We reviewed Alpine's `main/musl` and `main/gcc` recipes and patch inputs at aports commit `ca4b0e0d7454f6a24a9b2bcdfabe356a8f2e1c29`. Both upstream tarballs matched the recipes' SHA-512 digests. Alpine removes the x86-64 overrides for `memcpy` and `memmove`. The patches we checked left the applicable notices intact. The verifier reads the pinned musl tarball and individual GCC files that matched `gcc-15.2.0.tar.xz` (SHA-256 `438fd996826b0c82485a29da03a72d71d6e3541a83ec702df4271f6fe025d24e`). When any package revision changes, repeat the source, header and patch review before accepting the new build.

Two origins apply to every platform. GHC's configure step copies `utils/fs/fs.c` and `fs.h` into the runtime and ghc-internal. Both copies carry Tamar Christina's 2018–2019 credit. The identical xxHash headers in GHC and hashable name FARSH as the source of a 192-byte table. In `farsh.c` at commit `d74ef3a21cd4cde0a97639ec400f42c6169cca93`, read the hex literals of `FARSH_KEYS` in written order. The zero-based byte ranges [0, 128) and [180, 244) reproduce the table. The archive includes Bulat Ziganshin's MIT text alongside the xxHash notice.

### Where this ends

- The scan finds what gives a mark. Code that was copied without a word about it is not found, unless it is a large table. An example that was only found by reading is the UTF-8 decoder in GHC's `text`: 364 numbers from Bjoern Hoehrmann's page, with a comment that calls the page an explanation. A string with 64 escapes or more is a mark since then; a smaller table is not.
- A person can be wrong. An answer that calls a lead the package's own work, when it is not, passes every check. That is not rare, as the numbers below show. `half` has no word about OpenEXR, from which its two conversions come. The modules of `bytestring` that write floating-point numbers name the paper on the algorithm Ryu, and not Ulf Adams's code, whose names and comments they have.
- Therefore the C files without another holder were compared once, for v1.0.1, with 59 files that such code is often taken from: OpenEXR, Mbed TLS, LibTomCrypt, OpenSSL, Linux, FreeBSD and OpenBSD, libsodium, tiny-AES-c, tiny_sha3, poly1305-donna, scrypt, fastpbkdf2, cyb70289/utf8, NumPy, CPython and libgcc among them. It shows OpenEXR in `half`, Saarinen's Keccak and Bernstein's ChaCha in `crypton`, and Yibo Cai's code in `bytestring`.
- And every file with an answer `own` that names a model was compared once, for v1.0.1, with the published implementation of that model: a paper, a standard, a page or another program. The comparison looks for the same words in a row, the same names and the same numbers. Its result is in the reason of the answer.
  - Result: of 150 answers `own`, 42 named a model, and eight of these 42 did not hold. Five are now a work with a row or an absent work: the tables of `bytestring` and its modules, both after Ulf Adams's Ryu; `popcount16` in `text`; `Data.Graph` in `containers`; and Tiger in `crypton`. In two, what came from elsewhere is not compiled: casts in `binary` and documentation in `unicode-transforms`. The eighth was an answer for a whole directory of `hourglass`, with the clock of macOS in it. The runtime system's `WSDeque.c` had no lead at all, because the scan did not know its wording.
  - Compared: Ryu; `reinterpret-cast` and an answer on Stack Overflow for the casts in `binary` and `cereal`; Fredrik Lundh's search and CPython's; Larson's hash tables; Ueno's SML#; HBC 0.9999.5c and nhc98 for `Data.List` and `StgPrimFloat.c`; GNU's `getopt`, libiberty's `argv.c`, FreeBSD's `vfprintf.c` and `lndir.c` of the X Window System; King's thesis for `Data.Graph`, and the papers of Okasaki, Jones, and Asai and Kiselyov; PEP 383; `text-icu`; vncrypt, NTT's Camellia, RHash's Tiger, the Keccak team's XKCP and libsodium's XSalsa20 for `crypton`; RFC 2144, 3713, 7049 and 8439; and two pages of bit formulas.
  - Not compared, because nothing is published or it could not be had: what follows SEC 1, NIST SP 800-90A, and the papers of Tarjan and Yao and of Okasaki and Gill; and the code of Tiger's own authors.
- Neither comparison is a part of a build or a check, and a new package or version has not been compared. An `own` for a file that names no model rests on reading alone.
- Two routines of `crypton` follow origins that state no licence: its portable AES a tutorial on progressive-coding.com, and `gfmul_pclmuldq`, which is only in programs for x86-64, a figure in Intel's paper 323640. The owner decided to ship them and to say so. The rows and `NOTICE.md` say what is known, and nothing more.
- One file of GHC's `bytestring`, `cbits/itoa.c`, follows a page whose code says "Released under GPLv3". The owner decided the same for it. Whether and what that asks of a program is a legal question, and nothing here answers it.
- Three more routines are of this kind, and the owner decided the same for them. The work-stealing queue of GHC's runtime system, `rts/WSDeque.c`, follows the code in a paper that says "Copyright © 2013 ACM" and states no software licence. The clock of macOS in `hourglass`, which is only in programs for macOS, is an answer on Stack Overflow under CC BY-SA 3.0. `popcount16` in GHC's `text`, which is only in programs for x86-64, is from an article of Wikipedia under CC BY-SA 3.0.
- Some answers are readings that a specialist might judge differently: `nubBy` and `StgPrimFloat.c` in GHC, which name the compiler HBC, and of which the second has eight passages of HBC's `fltcode.c`; the merge sort in GHC's `Data.List`, which its comment calls originally contributed to the compiler nhc12 by Thomas Nordin; and one call of `mkdir` in the runtime system. One more has no mark and so no answer: a function in the runtime system's `LoadNativeObjPosix.c`, below a comment that quotes glibc.
- The extracts rest on a search for words like "copyright", "(c)" and "public domain". The code that writes them and the code that checks them each have their own, and the check refuses an extract of a file in which its own finds nothing. A name without these markers can escape the search.
- The native review covers the header families described above. A name in a link map cannot account for every header or prove that Alpine built a package from the reviewed inputs. Alpine may stop offering a reviewed revision. The check then blocks a new build until someone reviews the replacement.
- GHC's source distribution is taken to be the source of its binary distributions. They are the same release, and the libraries have the same licences on Hackage; nothing proves it byte for byte.

All of this is an engineering reading of the licences and not legal advice.

GMP is under the LGPL, which lets a user change it and link the program again. Each archive has its source, the source of everything else that is linked from source, these scripts, and `RELINKING.md`, which says how. Every build shows that it works: it links the program a second time with a GMP that announces itself, and runs it.

## What is checked

`check.py` unpacks the finished archive into a new place and checks only what came out of it:

| Check | What it shows |
| --- | --- |
| `archive.py` | only plain files and directories, no name that leaves the directory or meets another one, an unbroken archive |
| `verify.py` | exactly the expected files and modes; executables for this system and CPU; on Linux no loader and no library, on macOS only named system libraries, macOS 12, no code left to be found at run time; the pinned certificates; no dependency on a path of the build machine; every source against its pin or commit; and that the notices can be made again from their sources, byte for byte |
| `notices.py`, `scan.py` | the notices against the upstream sources, as described above, and the words in `REQUIRED` that have to be there whatever the other checks say |
| `controls.py` | planted faults, each refused for its own reason: in copies of the real archive, in the code that writes the notices, and in the data that writing and checking share |
| `runtime.py` | the launcher; versions, help and errors through every kind of link; which certificates are used, with and without the variables, and that a broken choice fails closed; Claude's login with a stand-in; the executable-level tests of the repository |
| the whole test suite | the program's own tests, built from the locked packages, on this platform |

Every program runs in an environment made from nothing, without a network, and with nokori's Keychain access switched off. On Linux the archive runs in Alpine 3.23, Debian 10 and Ubuntu 16.04. Which certificates the program uses is seen without a server: with usable ones it says `network_error`, since there is no network, and with unusable ones `tls_trust_unavailable`.

Not every guard has a test among the script tests. Those of `verify.py` that need a real program or a whole archive (its system and CPU, libraries, signature, modes, the checksums of the sources and of the build record) are seen refusing by the planted faults, in every build. One guard is seen by neither: the number of the certificates, which only the checksum of the whole file holds.

"No code left to be found at run time" is there because GHC links programs on macOS so that a missing library does not stop the linker. Such a program starts and prints its version, and ends when it needs the library.

The build also leaves the list of all objects that the linker took from libraries, `observed-objects.tsv`. It shows whether a certain file of a package is in the program. That the linker took an object does not mean that its code stayed. The list marks an object of which nothing stayed, by what the linker's map says that it kept.

The receipt of an archive has its checksum, those of the programs inside, the commits, the tools, the run and attempt, and the name of every check that ran. `collect.py` takes three receipts of one attempt or none. It asks each for every check that belongs to its platform, asks all three for the same tests, and makes the static checks again on the archives.

After a publication `published.py` installs by the documented commands. It compares what was downloaded with the kept checksums before it unpacks anything, and what was installed with the archive before it runs anything.

`selftest.py` tests the scripts themselves, against stand-ins for GitHub, Docker and mise where they use them. Each workflow run starts with these tests. On macOS, use `umask 022` in a [subshell](../../../docs/releasing.md#local-file-permissions) for the tests and for `begin` and `tooling`, which run them too. Keep the working and record directories private.

## Files

| File | What it does |
| --- | --- |
| `decide.py` | decides what a run is for; with `common.py`, `documented.py` and `github.py` it is all that a verification runs from the released tag |
| `preflight.py` | checks versions, notes and documented commands |
| `pins.py`, `packages.lock.tsv` | every input from outside |
| `lock.py` | reads the lock, writes cabal's project, compares the plan |
| `build.py`, `launcher.c` | fetches the inputs; builds the program, the launcher and the tests |
| `sources.py` | fetches and reads the upstream sources of the notices |
| `mapping.py` | works of others: licence, text, obligation, and what a person decided |
| `scan.py`, `dispositions.tsv` | the search for works of others, and the answer to each lead |
| `inventory.py` | what was linked; writes the notices |
| `notices.py`, `native.py` | compare the notices and native inputs with the pinned sources |
| `package.py`, `RELINKING.md` | puts the archive together |
| `archive.py`, `binary.py`, `verify.py`, `controls.py`, `runtime.py`, `check.py` | the checks above |
| `collect.py`, `identities.py` | the four files of a release; the comparison with the tested programs |
| `github.py` | reads a release and fills an empty draft |
| `published.py`, `documented.py` | installs a public release by the documented commands and checks it |
| `publish.py` | the steps of [the release procedure](../../../docs/releasing.md), for the maintainer; the workflow never runs it |

## Building one locally

Use a clean checkout on an Apple silicon Mac or a Linux host with Docker for its own architecture. On macOS, install the Xcode command line tools. The scripts use the system compiler, SDK, make, tar, codesign and sandbox-exec. Use Python 3.9 or later and Git. Allow network access for the pinned downloads and use a fresh output directory. Only one Mac build can use `/private/tmp/nokori-meter-build` at a time. Check that the path is free before starting.

```bash
SHA=$(git rev-parse HEAD)
OUT=$(mktemp -d "${TMPDIR:-/tmp}/nokori-package.XXXXXX")
python3 .github/scripts/release/package.py --source . --source-sha "$SHA" --tooling-sha "$SHA" --tag v1.1.0 --state candidate \
  --downloads "$OUT/downloads" --build "$OUT/build" --dist "$OUT/dist"
python3 .github/scripts/release/check.py --archive "$OUT"/dist/*.tar.gz --source . --source-sha "$SHA" --tooling-sha "$SHA" --tag v1.1.0 --state candidate \
  --build "$OUT/build" --downloads "$OUT/downloads" --evidence "$OUT/evidence" --run '{"repository": "local", "run": 1, "attempt": 1, "mode": "build"}'
```

A failed build on a Mac leaves `/private/tmp/nokori-meter-build` behind for reading, and the next one refuses to start while it is there. Remove it yourself when you have read it. On Linux the containers and the image of a build are removed in every case.

## Changing an input

- **A pin:** change its lines in `pins.py`. For a new GHC also read `GHC_LIBRARIES`, `BIGNUM_OWN` in `build.py`, the works in `mapping.py` that name GHC, and its source, as below.
- **Whatever goes into the program**, which is a package, GHC, GMP, `launcher.c` or a file under `src/`, `app/` or `cbits/`: its answers in `dispositions.tsv` are for one checksum. Fetch the sources, print the leads that have no answer, and read them where they are:

  ```bash
  python3 .github/scripts/release/build.py acquire --downloads downloads
  python3 .github/scripts/release/sources.py fetch --into downloads/notices
  python3 .github/scripts/release/scan.py leads --sources downloads/notices --packages downloads/packages --gmp downloads/gmp-6.3.0.tar.xz
  ```

  Write an answer for each, and a row in `mapping.py` for each new work, with a text from its own upstream. Only then put the new checksum into the `input` line; `scan.py inputs` prints them all. A licence that is unclear, or a text without a fixed origin, is a question for the owner.
- **The Haskell packages:** let cabal resolve the new versions against Hackage with the pinned GHC and `zlib +bundled-c-zlib`, then write the lock from its plan and index:

  ```bash
  python3 .github/scripts/release/lock.py update dist/cache/plan.json 01-index.tar packages/hackage.haskell.org > packages.lock.tsv
  ```

  Then read what changed for works of others, as above.
- **The certificates:** take the newest dated file from curl's [CA extract](https://curl.se/docs/caextract.html), and change its date, address, checksum and number in `pins.py`.
