"""Every input of the portable build from outside this repository, by checksum or digest.

The Haskell packages are in packages.lock.tsv. Alpine's packages are the exception: Alpine keeps only the current
build of a package, so build.py records what it installed, and inventory.py refuses versions that were not read."""

GHC_VERSION = "9.10.3"
CABAL_VERSION = "3.16.1.0"
_GHC = "https://downloads.haskell.org/ghc/9.10.3/"
_CABAL = "https://downloads.haskell.org/~cabal/cabal-install-3.16.1.0/"

# Official binary distributions; the checksums are those of upstream's SHA256SUMS.
GHC = {
    "macos-arm64": (_GHC + "ghc-9.10.3-aarch64-apple-darwin.tar.xz", "9f50ddd87be5cb994c719402778d6c7fdd341934fd4fbc0fcc3ecb40d49f860c"),
    "macos-x64": (_GHC + "ghc-9.10.3-x86_64-apple-darwin.tar.xz", "01e4ff9530c124408db0b0f9ec7e4be35b300a6aee939c5758d1acf22d51693f"),
    "linux-arm64": (_GHC + "ghc-9.10.3-aarch64-alpine3_18-linux.tar.xz", "4866d3b241c59860f2f6eaa2a5e96632113e57100b911ff8aa936665cc0045fe"),
    "linux-x64": (_GHC + "ghc-9.10.3-x86_64-alpine3_18-linux.tar.xz", "0253c087da23aabfb6521e741cd3a35d3fcde201d74e34cd293b2bbde722432d"),
}
CABAL = {
    "macos-arm64": (_CABAL + "cabal-install-3.16.1.0-aarch64-darwin.tar.xz", "e02f4561fbce72b198a3c6c81b9f211f9c7cbf40c073f8f2ee59f835dd1dd502"),
    "macos-x64": (_CABAL + "cabal-install-3.16.1.0-x86_64-darwin.tar.xz", "e09fec9aa6379d79a749d337446fa72f03f880a577d149c7b039592860bea095"),
    "linux-arm64": (_CABAL + "cabal-install-3.16.1.0-aarch64-linux-alpine3_22.tar.xz", "9a49d42a0d4962c960feab3ec2bcf6956bcc4ef04699237e4c0ab50037341f68"),
    "linux-x64": (_CABAL + "cabal-install-3.16.1.0-x86_64-linux-alpine3_12.tar.xz", "5ebe58932e7856dd08e5617414597c5d07799d72796faf24d23f2355ca37b3df"),
}

# GHC's own libraries that the program depends on, with the checksum of the licence text that GHC's distribution has
# for each. The runtime system is covered by the licence of the compiler.
GHC_LIBRARIES = {
    "array-0.5.8.0": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "base-4.20.2.0": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "binary-0.8.9.3": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "bytestring-0.12.2.0": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "containers-0.7": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "deepseq-1.5.0.0": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "directory-1.3.8.5": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "exceptions-0.10.9": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "filepath-1.5.4.0": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "ghc-bignum-1.3": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "ghc-boot-th-9.10.3": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "ghc-internal-9.1003.0": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "ghc-prim-0.12.0": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "integer-gmp-1.1": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "mtl-2.3.1": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "os-string-2.0.7": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "parsec-3.1.18.0": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "pretty-1.1.3.6": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "process-1.6.26.1": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "rts-1.0.2": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "stm-2.5.3.1": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "template-haskell-2.22.0.0": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "text-2.1.3": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "time-1.12.2": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "transformers-0.6.1.1": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
    "unix-2.8.7.0": "e06c13b8a117652621781c15d622bd4c62c568307954f7136955b4b656d14ec1",
}

# GMP, linked into the program on every target and shipped as source (LGPL).
GMP_VERSION = "6.3.0"
GMP_SOURCE = "gmp-6.3.0.tar.xz"
GMP_SHA256 = "a3c2b80201b89e68616f4ad30bc66aee4927c3ce50e33929ca819d5c43538898"
# Two mirrors of GNU, run by different people, then the two origins. The checksum decides, whoever answers.
GMP_URLS = ("https://mirrors.kernel.org/gnu/gmp/gmp-6.3.0.tar.xz", "https://mirrors.ocf.berkeley.edu/gnu/gmp/gmp-6.3.0.tar.xz",
            "https://ftp.gnu.org/gnu/gmp/gmp-6.3.0.tar.xz", "https://gmplib.org/download/gmp/gmp-6.3.0.tar.xz")

# Mozilla's root certificates as curl extracts them, shipped unchanged.
CA_DATE = "2026-12-03"
CA_URLS = ("https://curl.se/ca/cacert-2026-12-03.pem",)
CA_SHA256 = "e356a5219f234da64b8589947e3a6f1ed9fc0906358c8d354d804bf3c0ff2f12"
CA_CERTIFICATES = 113

# The oldest macOS that the executables declare.
MACOS_MINIMUM = "12.0"

# Linux builds run in this image; its C library is linked in.
ALPINE_IMAGE = "docker.io/library/alpine:3.23@sha256:469c9ea410b9215eaee7976ba6c0639039b444be8e5d638f7abbada189971eb2"
ALPINE_PACKAGES = ("bash", "binutils", "file", "g++", "gcc", "gmp", "libffi-dev", "m4", "make", "musl-dev", "ncurses-dev", "perl", "python3", "xz")
# The versions whose licences were read (upstream's part of Alpine's version).
ALPINE_REVIEWED = {"musl": "1.2.5", "gcc": "15.2.0"}


def hackage_urls(name, version, revision):
    base = "https://hackage.haskell.org/package/%s-%s/" % (name, version)
    return (base + "%s-%s.tar.gz" % (name, version),), (base + "revision/%d.cabal" % revision,)


# The client that the verification of a published release installs with. Not shipped.
MISE_VERSION = "2026.12.16"
_MISE = "https://github.com/jdx/mise/releases/download/v2026.12.16/mise-v2026.12.16-"
MISE = {
    "macos-arm64": (_MISE + "macos-arm64", "a1dfc4c8035be4b7d49f7c059cc5a665c218076b190fd05bec1965667d598eea"),
    "macos-x64": (_MISE + "macos-x64", "248ceb83def1a85710169efc05f4e177058da86c2aa283c09b94a06066657bd3"),
    "linux-arm64": (_MISE + "linux-arm64-musl", "248ff967c1ef1a96ea69fe4aa94c138c5b86fa00ac3c2feae7774fb1f4cc079e"),
    "linux-x64": (_MISE + "linux-x64-musl", "a2d7f681e9e704a519f2e95f61f9602cc7977b33c58411667575e3974981debf"),
}
