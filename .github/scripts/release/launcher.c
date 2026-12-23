/* bin/nokori of a portable release archive. Starts the program of the same tree,
     libexec/nokori-meter/nokori
   and names the certificates of the same tree in NOKORI_CA_BUNDLE, unless that variable already has a
   value. This is what the wrapper of the Nix package does. Nothing else changes: the program replaces this
   process, with the same arguments, working directory, signal dispositions and other variables, and its
   exit status is its own.

   A compiled program because a shell script would need readlink from PATH to follow a symbolic link to
   itself, and status bars start programs with short PATHs. On Linux it reads /proc/self/exe. */
#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#ifdef __APPLE__
#include <mach-o/dyld.h>
#include <stdint.h>
#endif

#define PROGRAM "libexec/nokori-meter/nokori"
#define BUNDLE "share/nokori-meter/ca-bundle.crt"

static int fail(const char *what, const char *path)
{
    fprintf(stderr, "nokori: %s %s: %s\n", what, path, strerror(errno));
    return 127;
}

/* The real path of this file, with symbolic links resolved. */
static const char *self(char *out)
{
#ifdef __APPLE__
    char named[PATH_MAX];
    uint32_t size = sizeof named;
    if (_NSGetExecutablePath(named, &size) != 0) {
        errno = ENAMETOOLONG;
        return NULL;
    }
    return realpath(named, out);
#else
    return realpath("/proc/self/exe", out);
#endif
}

static int below(char *out, const char *root, const char *path)
{
    int n = snprintf(out, PATH_MAX, "%s/%s", root, path);
    if (n >= 0 && n < PATH_MAX)
        return 1;
    errno = ENAMETOOLONG;
    return 0;
}

int main(int argc, char **argv)
{
    char root[PATH_MAX], program[PATH_MAX], bundle[PATH_MAX];
    const char *chosen;
    int up;

    (void)argc;
    if (!self(root))
        return fail("cannot find the place of", "bin/nokori");
    /* ROOT/bin/nokori: two names up. */
    for (up = 0; up < 2; up++) {
        char *slash = strrchr(root, '/');
        if (!slash) {
            errno = ENOENT;
            return fail("cannot find the tree around", "bin/nokori");
        }
        *slash = '\0';
    }
    if (!below(program, root, PROGRAM) || !below(bundle, root, BUNDLE))
        return fail("cannot name the files below", root);
    chosen = getenv("NOKORI_CA_BUNDLE");
    if ((!chosen || !*chosen) && setenv("NOKORI_CA_BUNDLE", bundle, 1) != 0)
        return fail("cannot set", "NOKORI_CA_BUNDLE");
    execv(program, argv);
    return fail("cannot start (the files of the archive belong together)", program);
}
