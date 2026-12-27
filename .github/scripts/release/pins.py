"""Every input of the portable build from outside this repository, by checksum or digest.

The Haskell packages are in packages.lock.tsv. Alpine's packages are the exception: Alpine keeps only the current
build of a package, so build.py records what it installed, and refuses versions of musl and GCC that were not read."""

import collections

GHC_VERSION = "9.10.3"
CABAL_VERSION = "3.16.1.0"
_GHC = "https://downloads.haskell.org/ghc/9.10.3/"
_CABAL = "https://downloads.haskell.org/~cabal/cabal-install-3.16.1.0/"

# Official binary distributions; the checksums are those of upstream's SHA256SUMS.
GHC = {
    "macos-arm64": (_GHC + "ghc-9.10.3-aarch64-apple-darwin.tar.xz", "9f50ddd87be5cb994c719402778d6c7fdd341934fd4fbc0fcc3ecb40d49f860c"),
    "linux-arm64": (_GHC + "ghc-9.10.3-aarch64-alpine3_18-linux.tar.xz", "4866d3b241c59860f2f6eaa2a5e96632113e57100b911ff8aa936665cc0045fe"),
    "linux-x64": (_GHC + "ghc-9.10.3-x86_64-alpine3_18-linux.tar.xz", "0253c087da23aabfb6521e741cd3a35d3fcde201d74e34cd293b2bbde722432d"),
}
CABAL = {
    "macos-arm64": (_CABAL + "cabal-install-3.16.1.0-aarch64-darwin.tar.xz", "e02f4561fbce72b198a3c6c81b9f211f9c7cbf40c073f8f2ee59f835dd1dd502"),
    "linux-arm64": (_CABAL + "cabal-install-3.16.1.0-aarch64-linux-alpine3_22.tar.xz", "9a49d42a0d4962c960feab3ec2bcf6956bcc4ef04699237e4c0ab50037341f68"),
    "linux-x64": (_CABAL + "cabal-install-3.16.1.0-x86_64-linux-alpine3_12.tar.xz", "5ebe58932e7856dd08e5617414597c5d07799d72796faf24d23f2355ca37b3df"),
}

# GHC's own libraries that the program depends on. Every build compares them with cabal's plan. Their licences are read
# in GHC's source (NOTICE_SOURCES), since GHC's binary distributions install the compiler's text for all of them.
GHC_LIBRARIES = (
    "array-0.5.8.0", "base-4.20.2.0", "binary-0.8.9.3", "bytestring-0.12.2.0", "containers-0.7", "deepseq-1.5.0.0",
    "directory-1.3.8.5", "exceptions-0.10.9", "filepath-1.5.4.0", "ghc-bignum-1.3", "ghc-boot-th-9.10.3",
    "ghc-internal-9.1003.0", "ghc-prim-0.12.0", "integer-gmp-1.1", "mtl-2.3.1", "os-string-2.0.7", "parsec-3.1.18.0",
    "pretty-1.1.3.6", "process-1.6.26.1", "rts-1.0.2", "stm-2.5.3.1", "template-haskell-2.22.0.0", "text-2.1.3",
    "time-1.12.2", "transformers-0.6.1.1", "unix-2.8.7.0",
)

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

_RAW = "https://raw.githubusercontent.com/"
# Where the licence texts of other projects come from, beside the locked packages and GMP. Read by sources.py; the compile
# step needs none of it. For a single file of a repository: its address names the commit, and git's id of the file is kept.
NoticeSource = collections.namedtuple("NoticeSource", "file url sha256 blob")
# File-specific notices and permissions. These files matched gcc-15.2.0.tar.xz from Alpine's recipe.
_GCC = _RAW + "gcc-mirror/gcc/5115c7e447fc07457443df874bf57840e8316d5f/"
GCC_FILES = {
    "COPYING.LIB": ("a9bdde5616ecdd1e980b44f360600ee8783b1f99b8cc83a2beb163a0a390e861", "2d2d780e6014b850ca3b8437452e24eba5f96508"),
    "include/longlong.h": ("32928b45f0903afd120cbd22e0a92edd4d8667a4de890734da6ef58156fb6134", "40f94243a1af3a9322d41127f82db3932e14a5f2"),
    "libgcc/libgcc2.c": ("00bd4be43efbd9f70f6c8918cfaf7453d5bc1516c469ecb38da8777da4850fcc", "92cb79dc8f8de0b59f94ca65369c1e56a911845c"),
    "libgcc/libgcc2.h": ("3e2e75ee5880394f1a362ee60095b9ce554324119e72841cf98045f384a914a2", "c121263cf32572b2e4d4f1cd499e355f09cdd3fa"),
    "libgcc/crtstuff.c": ("88dcd1a3ace8485020573c79a34797d209851ea27a22208d777a95d375d050b5", "b9767cd1eee2ea4e8d125dc07b30f936b8b14d2d"),
    "libgcc/unwind-dw2-fde.h": ("711ac18dcb7178b186a0f56a6ebbd9b2b0d42903f32116018f136a8d0a3eeda1", "b040b03e578be0dee4cd9d46ae7e2ef1158d66d2"),
    "gcc/coretypes.h": ("b914d5b2d697405b8a3b2ce959fdaf2653858c509f7ccf6b3222e132407e90a7", "a11ebd1509b586c106bf3192bbb66e1f94f2ec10"),
    "gcc/tsystem.h": ("981b61f2f1d4bb90d813071603e5119565cb403c02724a147576d71ebbe8af42", "efc59b14d46ca406a4274c892cb63ff68beb4635"),
    "libgcc/soft-fp/soft-fp.h": ("e8183cf960a0771a80d5e33e58ea6d64150ed213d3e107b3cdbc88f5f921cd08", "3799be4e09c680e328904c7999ce54c1d6f5631d"),
    "libgcc/config/aarch64/lse.S": ("39a7f4502ad77602b673ec7026fe5213a7e3d7f8acb2af2bb1ce26b0a3c638db", "cb24011d883d595ee727113d7ce4591e06c59c83"),
    "libgcc/config/aarch64/sfp-machine.h": ("64bd964b32004b327b6d3b06589c22d931cc669d716488a5ce80d03fb5f08d3e", "cc3116d6366038d7574f31134210595e6758e87f"),
    "libgcc/config/aarch64/sfp-exceptions.c": ("0aedc94ebfc6b4e7f5459b705c792675697cf3810ec12851dc2f0d8fbcb64717", "2580f248d9308109bce6297de28b79bf108e26c8"),
    "libgcc/config/aarch64/aarch64-asm.h": ("54644fc22ff9d8d07387fe9a31f16dc52a8f61db75b5b36f278fbcb102415a5c", "346100fec0722c7ee0bd6c4ed4b8115f0a0dd185"),
    "libgcc/config/aarch64/sync-cache.c": ("c2050b242e8f594ea2c290f34c5b025a23ec9f1688484c104ce4d3adaead5a55", "a89efe7b0011e2e673d0baa24639df99ea5d22c5"),
    "gcc/config/aarch64/aarch64.h": ("93556db8641dfa5b4f2e8edc58d2d3bad49b2b4265358222ee7247ec13c98b01", "e8bd8c73c1296f6ad0d8ab16177eab120afa6f9b"),
    "gcc/config/i386/i386.h": ("48c6435bd71d950114f48ad2154bfe39685a58bb257dcbb2a702963f176ac3ba", "e850b618b8facc8bd4e1ba9eb638624371ae7385"),
    "gcc/config/elfos.h": ("88f1bb23ee783141808e8bb92d07048b0e726fdffdc829fad50b5dca0e240d66", "afef22721a54849f6461da9e03404fbd48cc55c5"),
    "gcc/config/linux.h": ("ff3c91a68cc3ae6febdba4d6b0bd538082b784f6d292de80f3fed051bc6da78d", "d6280a4d4dd4d5fc05f07a7e38804b453591ea90"),
    "gcc/config/gnu-user.h": ("d9a8498773d08d2aade93eb9ecbcf213cd557cc0ac76fa9b4cc4a36a8cf5aaff", "4c4e31efa393698a643d5d515815661bf87c7911"),
    "libgcc/config/aarch64/value-unwind.h": ("7d3b3cdbf14f02bdfb7e17bc93099f3be2def4dc29fe445a895a5fa387cfbd09", "e1b564e91e04756c973f9d511decf1fe6d104404"),
    "libgcc/config/i386/value-unwind.h": ("37a11e7929aabdde5977e8cd5f8fd6349f02b5b1e3a196548f8344b31e358827", "642028b9a7f42142d370d067f72ec66f9614036a"),
    "libgcc/config/i386/elf-lib.h": ("7fcc99bf41f6f2b67fd77f98b2a2ff615f6282160351c45e3d02ff1dc54b7325", "ebd62588109db18e498e0e719ec8cb9ef00bb9bc"),
}
NOTICE_SOURCES = {
    **{"gcc/" + path: NoticeSource("GCC-" + path.replace("/", "-"), _GCC + path, sha, blob) for path, (sha, blob) in GCC_FILES.items()},
    # The table in xxHash 0.8.3, both in hashable and in GHC's runtime.
    "FARSH": NoticeSource("FARSH-LICENSE", _RAW + "Bulat-Ziganshin/FARSH/d74ef3a21cd4cde0a97639ec400f42c6169cca93/LICENSE",
        "45f50bc5bbb292bc1f051813ed234305070c9a184ec0017dfd09b9b380355b34", "2422b3ac07399b4e9ced01e76af5c48ec828762f"),
    # The release archive named in Alpine's musl APKBUILD, including the file-specific terms.
    "musl": NoticeSource("musl-1.2.5.tar.gz", "https://distfiles.alpinelinux.org/distfiles/v3.23/musl-1.2.5.tar.gz",
        "a9a118bbe84d8764da0ea0d28b3ab3fae8477fc7e4085d90102b8596fc7c75e4", None),
    # http-client at the commit of its tag http-client-0.7.19: what its Hackage archive leaves out of publicsuffixlist/
    "publicsuffixlist-LICENSE": NoticeSource("publicsuffixlist-LICENSE", _RAW + "snoyberg/http-client/a0b418c12ff3c9878f21bff92bb174c239a9cfe3/http-client/publicsuffixlist/LICENSE",
        "deab0f0508b1a651e7e47a93799dd2176f6d442c9cd69d255f6871072739b1a5", "0fc5e2e0b168d5d0188470d74bff9db8d4ebb4fa"),
    "publicsuffixlist.cabal": NoticeSource("publicsuffixlist.cabal", _RAW + "snoyberg/http-client/a0b418c12ff3c9878f21bff92bb174c239a9cfe3/http-client/publicsuffixlist/publicsuffixlist.cabal",
        "645d2c99572cb721804db8b2c5cf2284cf4043ca3cfcaa1b493cfcd3cd05bd82", "ccb3c205b032bf999949dd28d92902baa542e7a8"),
    "effective_tld_names.dat": NoticeSource("effective_tld_names.dat", _RAW + "snoyberg/http-client/a0b418c12ff3c9878f21bff92bb174c239a9cfe3/http-client/publicsuffixlist/effective_tld_names.dat",
        "73e0d2ed3d43a67984a5a2d36281be2331cd2ecd62dcc1acd12e1f9fea1f4876", "f8941f7ac9c2e8c64a326b920445f1252c2fb06b"),
    # the list's own repository
    "MPL-2.0": NoticeSource("MPL-2.0", _RAW + "publicsuffix/list/fb7b2f6c14cfb03225337305b59adbc9a0fadc1e/LICENSE",
        "66a3107d5ad6a058aab753eaac2047ccb2ed0e39465dd0fe5844da3e300d5172", "ee6256cdb62a765749a71aae3abea32884301cd1"),
    # SPDX's copy of Unicode's licence, at its release 3.23. Unicode's own address changes every year, and its repositories
    # have copyright lines of their own; this copy has the line for the data files
    "Unicode-3.0": NoticeSource("Unicode-3.0", _RAW + "spdx/license-list-data/8c0ba506bd1be224c2a5454b7b12cfe080068e5c/text/Unicode-3.0.txt",
        "f7db81051789b729fea528a63ec4c938fdcb93d9d61d97dc8cc2e9df6d47f2a1", "11f2842a303a7935740f7a1d09139b0b9c28c3b6"),
    # BLAKE2's own repository
    "CC0-1.0": NoticeSource("CC0-1.0", _RAW + "BLAKE2/BLAKE2/ed1974ea83433eba7b2d95c5dcd9ac33cb847913/COPYING",
        "a2010f343487d3f7618affe54f789f5487602331c0a8d03f49e9a7c547cf0499", "0e259d42c996742e9e3cba14c677129b2c1b6311"),
    # GCC 15.2.0, a mirror
    "GCC-exception-3.1": NoticeSource("GCC-exception-3.1", _GCC + "COPYING.RUNTIME",
        "9d6b43ce4d8de0c878bf16b54d8e7a10d9bd42b75178153e3af6a815bdc90f74", "e1b3c69c179dfaff5744ea4bf853e6b0d90c9ef9"),
    "GCC-COPYING3": NoticeSource("GCC-COPYING3", _GCC + "COPYING3",
        "8ceb4b9ee5adedde47b31e975c1d90c73ad27b6b165a1dcd80c7c545eb65b903", "94a9ed024d3859793618152ea559a168bbcbb5e2"),
    # the time zone database, release 2025a
    "tz-LICENSE": NoticeSource("tz-LICENSE", _RAW + "eggert/tz/a8e2fcd87bc5f83fec0a76652095e8d7881b0763/LICENSE",
        "0613408568889f5739e5ae252b722a2659c02002839ad970a63dc5e9174b27cf", "8ba4399c622d3a1a3175865c39c3469e82539795"),
    # Decaf at upstream's commit of its tag v1.0.2, a mirror
    "decaf-LICENSE": NoticeSource("decaf-LICENSE", _RAW + "potatosalad/ed448goldilocks/da2f2f9b2ab1bce9a2bb77e4f37037ee135fdd72/LICENSE.txt",
        "5766656100d5fee92e7f42c763fdc0fc4356d9158ac81bf0b89d594796cedc65", "7da9007ebb59f11bb505d2973dd8d411418f6afe"),
    # Apache Flink's copy of the licence on http://bjoern.hoehrmann.de/utf-8/decoder/dfa/, which has no fixed version
    "hoehrmann-LICENSE": NoticeSource("hoehrmann-LICENSE", _RAW + "apache/flink/d2f186c33350e16df76dbf762a4f7720f581873b/flink-dist/src/main/resources/META-INF/licenses/LICENSE.hoehrmann-utf8.txt",
        "2f34da51532a532d77da91783822abfa148eab0a040d9338bcc1434ec03502da", "b6e94dde30526bde0c2bbda47e4a414ccaa9f66c"),
    # OpenEXR at its tag v2.5.5, whose files still have their first notice
    "openexr-half": NoticeSource("openexr-half.cpp", _RAW + "AcademySoftwareFoundation/openexr/4212416433a230334cef0ac122cb8d722746035d/IlmBase/Half/half.cpp",
        "2f09a8d2fc2d33d959403059a6adf9d384f8f9ba3d5b7aa6c23fad0a1dd6ddf2", "09a50aa2fc161c550d42397c218e170a7152c5be"),
    "tiny-sha3-LICENSE": NoticeSource("tiny-sha3-LICENSE", _RAW + "mjosaarinen/tiny_sha3/dcbb3192047c2a721f5f851db591871d428036a9/LICENSE",
        "4633fc5859344c6f244939c27700fb941d12c4636215a8eccde17d9a6d1dcb0d", "d2d484d8820dcf5484212735dfc0e0f165db353e"),
    "cai-utf8-LICENSE": NoticeSource("cai-utf8-LICENSE", _RAW + "cyb70289/utf8/f454933058e14f6c40fa5d26db6cf717bc14fa1b/LICENSE",
        "5a629d2b868081d8af08bbce5d038116f3a0e2e0d4ce9adf4d53f14e76b6b2e0", "c1f087ecc8250ac9e9207787c89911c926328826"),
    # OpenBSD's copy of D. J. Bernstein's chacha-merged.c, with his dedication at its head
    "chacha-merged": NoticeSource("chacha_private.h", _RAW + "openbsd/src/00e7bee78fd7b36a39ff83f814794bce4d1ee084/sys/crypto/chacha_private.h",
        "fd0e627d27513adb18a1461ca54722ccd84893450e376ec451c7ff1c261b33d0", "8c926ea4b0c324c82eda06cb3dc3f0b0d1f2feb8"),
    # Ulf Adams's reference implementation of Ryu, which offers a choice of two licences; the head of a file has the copyright line
    "ryu-Apache-2.0": NoticeSource("ryu-LICENSE-Apache2", _RAW + "ulfjack/ryu/4c0618b0e44f7ef027ebae05d2cc7812048f7c8f/LICENSE-Apache2",
        "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4", "261eeb9e9f8b2b4b0d119366dda99c6fd7d35c64"),
    "ryu-BSL-1.0": NoticeSource("ryu-LICENSE-Boost", _RAW + "ulfjack/ryu/4c0618b0e44f7ef027ebae05d2cc7812048f7c8f/LICENSE-Boost",
        "c9bff75738922193e67fa726fa225535870d2aa1059f91452c411736284ad566", "36b7cd93cdfbac762f5be4c6ce276df2ea6305c2"),
    "ryu-d2s": NoticeSource("ryu-d2s.c", _RAW + "ulfjack/ryu/4c0618b0e44f7ef027ebae05d2cc7812048f7c8f/ryu/d2s.c",
        "d24323c7eb77d63f1e52c415212b50060b776f0883525d907d04954fcd48cf64", "41de8756cd4a08578ec75f4b26576f8748ed17d6"),
    # the commit that the package random names
    "bounded-rands": NoticeSource("bounded32.cpp", _RAW + "imneme/bounded-rands/3d71f53c975b1e5b29f2f3b05a74e26dab9c3d84/bounded32.cpp",
        "897b832940d1f0d986696b555fd2cf5cf90ede5d6661a3aef2dceba7d3a8f8e4", "765cb3d6944ec932b7945967a1e3e2e8e742165e"),
    # GHC's source; the checksum is that of upstream's SHA256SUMS
    "ghc": NoticeSource("ghc-9.10.3-src.tar.xz", _GHC + "ghc-9.10.3-src.tar.xz",
        "d266864b9e0b7b741abe8c9d6a790d7c01c21cf43a1419839119255878ebc59a", None),
    # musl at the commit of its tag v1.2.5, a mirror. The file was compared byte for byte with the one in the release archive musl-1.2.5.tar.gz
    # (SHA-256 a9a118bbe84d8764da0ea0d28b3ab3fae8477fc7e4085d90102b8596fc7c75e4) of musl.libc.org, a server that does not always answer
    "musl-COPYRIGHT": NoticeSource("musl-COPYRIGHT", _RAW + "ifduyue/musl/0784374d561435f7c787a555aeab8ede699ed298/COPYRIGHT",
        "f9bc4423732350eb0b3f7ed7e91d530298476f8fec0c6c427a1c04ade22655af", "c1628e9ac84f927fe791124ec172fb61c760bb9b"),
    # packages that others copied code from, on Hackage
    "singletons": NoticeSource("singletons-2.0.1.tar.gz", "https://hackage.haskell.org/package/singletons-2.0.1/singletons-2.0.1.tar.gz",
        "fd149d3da367eebe81728a7a61389f18bb18b3cddd611b7aed6c0b265110ba41", None),
    "lens": NoticeSource("lens-5.2.3.tar.gz", "https://hackage.haskell.org/package/lens-5.2.3/lens-5.2.3.tar.gz",
        "df1e8ca8dd89d884994e0c80761a972088326fa43ed5d47c01b14abb710b994d", None),
    "filepath": NoticeSource("filepath-1.4.2.2.tar.gz", "https://hackage.haskell.org/package/filepath-1.4.2.2/filepath-1.4.2.2.tar.gz",
        "bdd64be4dcdb0f712651a73833351c6ee0768e367786fc63e3510bf53e952667", None),
    "bspack": NoticeSource("bspack-0.0.4.tar.gz", "https://hackage.haskell.org/package/bspack-0.0.4/bspack-0.0.4.tar.gz",
        "eba20bf4322d3fedf703f47623663f75313f4d76aa783da42f65753b340bfc5b", None),
    "blaze-builder-enumerator": NoticeSource("blaze-builder-enumerator-0.2.1.0.tar.gz", "https://hackage.haskell.org/package/blaze-builder-enumerator-0.2.1.0/blaze-builder-enumerator-0.2.1.0.tar.gz",
        "50f52918a130e81971d01782ead343cdc9bfbf7270ec1e5630943e6b5d23bf96", None),
    "th-desugar": NoticeSource("th-desugar-1.17.tar.gz", "https://hackage.haskell.org/package/th-desugar-1.17/th-desugar-1.17.tar.gz",
        "9f879fca6e952c75d53d4c923cf0162aaacca466cde71f1718147a7c72a20028", None),
    "file-embed": NoticeSource("file-embed-0.0.16.0.tar.gz", "https://hackage.haskell.org/package/file-embed-0.0.16.0/file-embed-0.0.16.0.tar.gz",
        "5f18672eff936355557cdd163905451205d7ee22742edac313dd27cf42a3f415", None),
    "utf8-string": NoticeSource("utf8-string-1.0.2.tar.gz", "https://hackage.haskell.org/package/utf8-string-1.0.2/utf8-string-1.0.2.tar.gz",
        "ee48deada7600370728c4156cb002441de770d0121ae33a68139a9ed9c19b09a", None),
    "web-routes": NoticeSource("web-routes-0.27.16.tar.gz", "https://hackage.haskell.org/package/web-routes-0.27.16/web-routes-0.27.16.tar.gz",
        "d8e6857cd9b3677b81023d11db4d5795a003599f5c079302a9c8d1e546868398", None),
    "blaze-textual": NoticeSource("blaze-textual-0.2.3.1.tar.gz", "https://hackage.haskell.org/package/blaze-textual-0.2.3.1/blaze-textual-0.2.3.1.tar.gz",
        "dd2acac978433e4001302190e530829707203febbc664966c3d347ecac5717b2", None),
}

# The oldest macOS that the executables declare.
MACOS_MINIMUM = "12.0"

# Linux builds run in this image; its C library is linked in.
ALPINE_IMAGE = "docker.io/library/alpine:3.23@sha256:469c9ea410b9215eaee7976ba6c0639039b444be8e5d638f7abbada189971eb2"
ALPINE_PACKAGES = ("bash", "binutils", "file", "g++", "gcc", "gmp", "libffi-dev", "m4", "make", "musl-dev", "ncurses-dev", "perl", "python3", "xz")
# Source and patch review at Alpine aports ca4b0e0d7454f6a24a9b2bcdfabe356a8f2e1c29, main/{musl,gcc}.
# Keep the upstream versions for paths and notices. Only these package builds have been reviewed.
ALPINE_REVIEWED = {"musl": "1.2.5", "gcc": "15.2.0"}
ALPINE_BUILDS = {name: ALPINE_REVIEWED[source] + revision
                 for source, revision, packages in (("musl", "-r24", ("musl", "musl-dev")), ("gcc", "-r2", ("gcc", "libgcc")))
                 for name in packages}


def hackage_urls(name, version, revision):
    base = "https://hackage.haskell.org/package/%s-%s/" % (name, version)
    return (base + "%s-%s.tar.gz" % (name, version),), (base + "revision/%d.cabal" % revision,)


# The client that the verification of a published release installs with. Not shipped.
MISE_VERSION = "2026.12.16"
# How long it holds a release back from a command without a version, when no setting says otherwise. It does not state
# this value when asked; the source is its settings.toml at the tag of this version (minimum_release_age, default_docs).
MISE_AGE_LIMIT = "24h"
_MISE = "https://github.com/jdx/mise/releases/download/v2026.12.16/mise-v2026.12.16-"
MISE = {
    "macos-arm64": (_MISE + "macos-arm64", "a1dfc4c8035be4b7d49f7c059cc5a665c218076b190fd05bec1965667d598eea"),
    "linux-arm64": (_MISE + "linux-arm64-musl", "248ff967c1ef1a96ea69fe4aa94c138c5b86fa00ac3c2feae7774fb1f4cc079e"),
    "linux-x64": (_MISE + "linux-x64-musl", "a2d7f681e9e704a519f2e95f61f9602cc7977b33c58411667575e3974981debf"),
}
