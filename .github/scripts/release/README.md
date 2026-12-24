# Portable release archives

How the four archives of a release are made, what the checks show, and how to change an input. How a release is done with them, step by step, is in [the release procedure](../../../docs/releasing.md).

| Archive | Runner | Program |
| --- | --- | --- |
| `nokori-meter-vX.Y.Z-macos-arm64.tar.gz` | `macos-15` | links libraries of macOS only |
| `nokori-meter-vX.Y.Z-macos-x64.tar.gz` | `macos-15-intel` | links libraries of macOS only |
| `nokori-meter-vX.Y.Z-linux-arm64.tar.gz` | `ubuntu-24.04-arm` | static, against musl |
| `nokori-meter-vX.Y.Z-linux-x64.tar.gz` | `ubuntu-24.04` | static, against musl |

`SHA256SUMS` covers the four. [The installation guide](../../../docs/installation.md#what-a-release-archive-holds) shows what is in one. The vendors' clients `codex`, `gh` and `claude` are never in an archive: they hold the user's logins.

## How they are built, and why this way

- **One route for all four.** GHC and cabal-install are the official binary distributions, by checksum. The pinned nixpkgs has no Intel macOS, and a program built by Nix does not run without its store.
- **The Haskell packages are a locked set of sources** (`packages.lock.tsv`), at the versions of the pinned nixpkgs, plus the C sources of zlib, which the Nix package takes from nixpkgs instead. Each source and each revision of its metadata has a checksum. They are fetched first, each at most three times. The build then runs without a network, from a local directory, and cabal's plan must be exactly the lock. Hackage's index is not used.
- **GMP is built from its source and linked statically**, for any CPU of the architecture. GHC's distribution for macOS has a GMP of its own inside `ghc-bignum`, and the linker takes that one whatever else it is given. `build.py` removes it from its private copy of GHC. The source is fetched from the first of four addresses that has the pinned bytes: two mirrors of GNU, then GNU and GMP themselves. The origins come last because in December 2026 some of GitHub's machines could not connect to one or both of them.
- **For Intel Macs, GMP is built from C alone**, with its own option `--disable-assembly`; its source is unchanged. GMP's assembly for x86-64 has two branches of one byte into another function, in `mpn_add_nc` and `mpn_sub_nc`. Apple's linker ld-1267, seen in December 2026 with clang 21.0.0, links them to the beginning of that function. The program then computes wrongly without a word. GMP's own tests, which every build runs, find this; the tests of nokori might not. The Linux build does not have the problem: there the assembler settles these branches itself. C is slower than assembly, which does not matter for the few large numbers that nokori handles. `branches.py` looks at every object that was linked into the two executables for Intel Macs and ends the build when one has such a branch. It looks for this one fault and says nothing about others.
- **A launcher names the certificates.** nokori reads them from a file, and the output contract fixes the order: `SSL_CERT_FILE`, `NOKORI_CA_BUNDLE`, the system. The launcher sets the second one when it is unset or empty, like the wrapper of the Nix package, so the program needs no rule of its own for archives. It is compiled because a shell script would need `readlink` from a `PATH` that a status bar may not have.
- **The place of the build is fixed**, `/private/tmp/nokori-meter-build` or `/build`: two of its paths end up in the program.

## Whose code is inside

`COMPONENTS.tsv` and `NOTICE.md` in each archive answer this. They rest on three observations (`inventory.py`):

1. **What was linked.** Every object in the linker's map must have a known owner, or the build ends.
2. **What it came from.** Every package that the program depends on in cabal's plan is listed, linked or not, because GHC copies code of one package into another without a trace in the map. The plan must agree with the lock (`program` or `build`) and with `GHC_LIBRARIES` in `pins.py`.
3. **What was read.** Code of other projects inside those packages (`WORKS`) was found in December 2026 by searching their sources for statements of origin and copyright, and by reading what was found. `REVIEWED` ties the list to the lock that was read: another lock ends the build until it was read as well.

Where this ends: code that was copied without a word about it is not found. Headers of other projects that are merely included are not listed. Alpine's packages have no pin, because Alpine keeps only the current build of each; the build ends when its musl or GCC is not of the version whose licence was read. The files `NOTICES-IN-SOURCE.txt` are made by a search and claim no completeness; the sources in the archive are the authority. All of this is an engineering reading of the licences and not legal advice.

GMP is under the LGPL, which lets a user change it and link the program again. Each archive has its source, the source of everything else that is linked from source, these scripts, and `RELINKING.md`, which says how. Every build shows that it works: it links the program a second time with a GMP that announces itself, and runs it.

## What is checked

`check.py` unpacks the finished archive into a new place and checks only what came out of it:

| Check | What it shows |
| --- | --- |
| `archive.py` | only plain files and directories, no name that leaves the directory or meets another one, an unbroken archive |
| `verify.py` | exactly the expected files and modes; executables for this system and CPU; on Linux no loader and no library, on macOS only named system libraries, macOS 12, no code left to be found at run time; the pinned certificates; no path of a build machine; every source against its pin or commit; every notice made again from those sources and compared byte for byte; and the notices that are written down in `REQUIRED`, whatever the first comparison says |
| `controls.py` | faults planted in copies of the real archive, each refused for its own reason |
| `runtime.py` | the launcher; versions, help and errors through every kind of link; which certificates are used, with and without the variables, and that a broken choice fails closed; Claude's login with a stand-in; the executable-level tests of the repository |
| the whole test suite | the program's own tests, built from the locked packages, on this platform |

Every program runs in an environment made from nothing, without a network, and with nokori's Keychain access switched off. On Linux the archive runs in Alpine 3.23, Debian 10 and Ubuntu 16.04. Which certificates the program uses is seen without a server: with usable ones it says `network_error`, since there is no network, and with unusable ones `tls_trust_unavailable`.

"No code left to be found at run time" is there because GHC links programs on macOS so that a missing library does not stop the linker. Such a program starts and prints its version, and ends when it needs the library.

The receipt of an archive has its checksum, those of the programs inside, the commits, the tools, the run and attempt, and the name of every check that ran. `collect.py` takes four receipts of one attempt or none. It asks each for every check that belongs to its platform, asks all four for the same tests, and makes the static checks again on the archives.

After a publication `published.py` installs by the documented commands. It compares what was downloaded with the kept checksums before it unpacks anything, and what was installed with the archive before it runs anything.

`selftest.py` tests the scripts themselves, against stand-ins for GitHub, Docker and mise where they use them. It runs first in every run.

## Files

| File | What it does |
| --- | --- |
| `preflight.py` | decides what a run is for; checks versions, notes and documented commands |
| `pins.py`, `packages.lock.tsv` | every input from outside |
| `lock.py` | reads the lock, writes cabal's project, compares the plan |
| `build.py`, `launcher.c` | fetches the inputs; builds the program, the launcher and the tests |
| `branches.py` | for Intel Macs, finds branches that Apple's linker may link wrongly |
| `inventory.py`, `licences/` | whose code is inside; notices |
| `package.py`, `RELINKING.md` | puts the archive together |
| `archive.py`, `binary.py`, `verify.py`, `controls.py`, `runtime.py`, `check.py` | the checks above |
| `collect.py`, `identities.py` | the five files of a release; the comparison with the tested programs |
| `github.py` | reads a release and fills an empty draft |
| `published.py`, `documented.py` | installs a public release by the documented commands and checks it |
| `publish.py` | the steps of [the release procedure](../../../docs/releasing.md), for the maintainer; the workflow never runs it |

## Building one locally

On a Mac, for its own architecture; on Linux with Docker. The checkout has to be clean:

```bash
SHA=$(git rev-parse HEAD)
OUT=$(mktemp -d "${TMPDIR:-/tmp}/nokori-package.XXXXXX")
python3 .github/scripts/release/package.py --source . --source-sha "$SHA" --tooling-sha "$SHA" --tag v1.0.0 --state candidate \
  --downloads "$OUT/downloads" --build "$OUT/build" --dist "$OUT/dist"
python3 .github/scripts/release/check.py --archive "$OUT"/dist/*.tar.gz --source . --source-sha "$SHA" --tooling-sha "$SHA" --tag v1.0.0 --state candidate \
  --build "$OUT/build" --evidence "$OUT/evidence" --run '{"repository": "local", "run": 1, "attempt": 1, "mode": "build"}'
```

A failed build on a Mac leaves `/private/tmp/nokori-meter-build` behind for reading, and the next one refuses to start while it is there. Remove it yourself when you have read it. On Linux the containers and the image of a build are removed in every case.

## Changing an input

- **A pin:** change its lines in `pins.py`. For a new GHC read `GHC_LIBRARIES`, `BIGNUM_OWN` in `build.py` and the entries of `WORKS` that name GHC again.
- **The Haskell packages:** let cabal resolve the new versions against Hackage with the pinned GHC and `zlib +bundled-c-zlib`, then write the lock from its plan and index:

  ```bash
  python3 .github/scripts/release/lock.py update dist/cache/plan.json 01-index.tar packages/hackage.haskell.org > packages.lock.tsv
  ```

  Read the sources of what changed for works of other projects, bring `WORKS` up to date, and only then set `REVIEWED` to the checksum of the new lock.
- **The certificates:** take the newest dated file from curl's [CA extract](https://curl.se/docs/caextract.html), and change its date, address, checksum and number in `pins.py`.
