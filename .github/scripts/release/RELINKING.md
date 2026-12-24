# Relinking nokori with a modified GMP

`libexec/nokori-meter/nokori` contains the GNU Multiple Precision Arithmetic Library (GMP) @GMP_VERSION@, linked
statically. GMP is free software under the GNU LGPL, version 3 or later, or the GNU GPL, version 2 or later. You may
change it and use the program with your version. This directory has what that takes:

| File | What it is |
| --- | --- |
| `gmp/` | the licences of GMP |
| `sources/@GMP_SOURCE@` | the source of GMP that was linked, unchanged from its release |
| `sources/nokori-meter-source.tar.gz` | the source of nokori |
| `sources/packages/` | the source of every Haskell package that the program and its tests are built from |
| `sources/release-scripts.tar.gz` | the scripts that built this archive |

The build also needs GHC @GHC_VERSION@ and cabal-install @CABAL_VERSION@. The scripts fetch the official distributions
and check them against the checksums in `pins.py`. Everything else comes from this archive.

GHC's distribution for macOS brings its own copy of GMP. The scripts remove it from their private copy of GHC, so the
program can only get the GMP that you give them.

The build is for the CPU that it runs on, so use a computer of the kind that the archive is for. On an Apple silicon Mac
you can relink the Intel program if you write `arch -x86_64 /usr/bin/python3` for each `python3` below. Rosetta then
translates the compiler and GMP's tests. This takes longer, and does not show how the result runs on an Intel processor.

For Intel Macs the scripts build GMP from C, with its option `--disable-assembly`, because a linker of Apple links two
branches in GMP's assembly for that processor wrongly. A change that you make to its x86-64 assembly therefore has no
effect in that program. The build also ends if any object that it links has a branch of this kind.

## macOS

You need Apple's command line tools and Python 3.9 or later. Run this in the directory of this file:

```bash
mkdir ~/nokori-relink
cp -R sources ~/nokori-relink/downloads
cp ../share/nokori-meter/ca-bundle.crt ~/nokori-relink/downloads/
cd ~/nokori-relink
tar -xzf downloads/release-scripts.tar.gz
tar -xJf downloads/@GMP_SOURCE@
```

Change what you like in `@GMP_DIRECTORY@/`, then build with it:

```bash
COPYFILE_DISABLE=1 tar -cJf modified-gmp.tar.xz @GMP_DIRECTORY@
python3 release/build.py acquire --downloads downloads
python3 release/build.py build --downloads downloads --source downloads/nokori-meter-source.tar.gz \
  --gmp modified-gmp.tar.xz --out out
```

## Linux

The program is linked against the C library of Alpine Linux, so the build runs in Alpine. With Docker, prepare and
change the source as above, then:

```bash
tar -cJf modified-gmp.tar.xz @GMP_DIRECTORY@
docker run --rm -v "$PWD:/relink" -w /relink @ALPINE_IMAGE@ sh -euc '
  apk add --no-cache curl @ALPINE_PACKAGES@
  python3 release/build.py acquire --downloads downloads
  python3 release/build.py build --downloads downloads --source downloads/nokori-meter-source.tar.gz \
    --gmp modified-gmp.tar.xz --out out'
```

## Using the result

`out/nokori` is the relinked program. Put it in the place of `libexec/nokori-meter/nokori` in your copy of the archive;
nothing checks or refuses a changed program. On macOS the build signs it ad hoc, which needs no account or key.
