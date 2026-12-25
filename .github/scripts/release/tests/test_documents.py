import glob
import os
import re
import unittest

from common import read_text

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../.."))
PAGES = [os.path.join(ROOT, "README.md"), os.path.join(ROOT, "CHANGELOG.md"), os.path.join(ROOT, ".github/scripts/release/README.md")] + sorted(glob.glob(os.path.join(ROOT, "docs/**/*.md"), recursive=True))


def without_code(text):
    return re.sub(r"^ *```.*?^ *```$", "", text, flags=re.M | re.S)


def anchors(text):
    """The anchors that GitHub gives the headings of a page."""
    found, seen = set(), {}
    for heading in re.findall(r"^#{1,6} (.+)$", without_code(text), re.M):
        plain = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading).replace("`", "").lower()
        slug = re.sub(r"[^\w\- ]", "", plain).replace(" ", "-")
        number = seen.get(slug, 0)
        seen[slug] = number + 1
        found.add(slug if number == 0 else "%s-%d" % (slug, number))
    return found


def broken(page, text):
    """The relative links of a page that lead nowhere."""
    found = []
    for target in re.findall(r"\]\(([^)\s]+)\)", re.sub(r"`[^`\n]*`", "", without_code(text))):
        if re.match(r"[a-z]+:", target):
            continue
        path, _, anchor = target.partition("#")
        file = os.path.normpath(os.path.join(os.path.dirname(page), path)) if path else page
        if not os.path.exists(file) or anchor and anchor not in anchors(read_text(file)):
            found.append(target)
    return found


def unpasteable(text):
    """What a reader's zsh, the shell of macOS, takes otherwise than bash: $NAME:r and the like are modifiers,
    and a comment after an assignment is a command."""
    blocks = re.findall(r"^ *```bash\n(.*?)^ *```$", text, re.M | re.S)
    return [m.group(0) for b in blocks for m in re.finditer(r"\$\w+:[a-zA-Z&]|^\s*\w+=\S*\s+#.*$", b, re.M)]


# Wordings that count four targets, or give macOS a second CPU. A page may say what was: these forms say what is.
FOUR = re.compile(r"\b(on|for) (both|each|either) (CPU|processor|architecture)s?|macOS and Linux on (both|each|either)|\bfour (archives|targets|platforms|builds)|macOS \((Apple Silicon|ARM64) and (Intel|x86-64)\)", re.I)


class Documents(unittest.TestCase):
    def test_no_page_counts_four_targets(self):
        for old in ("a locked set of sources, for macOS and Linux on both CPUs.", "the four archives", "on each processor", "archives for macOS (Apple Silicon and Intel)"):
            self.assertRegex(old, FOUR)
        for page in PAGES + [os.path.join(ROOT, ".github/scripts/release", n) for n in ("README.md", "RELINKING.md")]:
            now = read_text(page).split("\n## 1.0.0\n")[0]  # in the changelog, what follows is history
            self.assertEqual([m.group(0) for m in FOUR.finditer(now)], [], page)

    def test_the_pages_are_there(self):
        names = {os.path.relpath(p, ROOT) for p in PAGES}
        self.assertLessEqual({"README.md", "docs/installation.md", "docs/releasing.md", "docs/output-contract.md"}, names)

    def test_every_page_of_docs_can_be_reached_from_the_README(self):
        linked = set(re.findall(r"\]\((docs/[^)#]+)", read_text(PAGES[0])))
        self.assertEqual(linked, {os.path.relpath(p, ROOT) for p in PAGES if "/docs/" in p})

    def test_links_and_anchors(self):
        for page in PAGES:
            with self.subTest(os.path.relpath(page, ROOT)):
                self.assertEqual(broken(page, read_text(page)), [])

    def test_code_fences_are_closed_and_named(self):
        for page in PAGES:
            with self.subTest(os.path.relpath(page, ROOT)):
                fences = re.findall(r"^ *```(.*)$", read_text(page), re.M)
                self.assertEqual(len(fences) % 2, 0)
                self.assertTrue(all(fences[0::2]) and not any(fences[1::2]))

    def test_commands_mean_the_same_in_zsh(self):
        for page in PAGES:
            with self.subTest(os.path.relpath(page, ROOT)):
                self.assertEqual(unpasteable(read_text(page)), [])

    def test_the_checks_find_what_they_look_for(self):
        page = PAGES[0]
        self.assertEqual(broken(page, "[a](docs/none.md) [b](docs/installation.md#none) [c](#none) [d](docs/installation.md#install) [e](https://x/y)"), ["docs/none.md", "docs/installation.md#none", "#none"])
        self.assertEqual(unpasteable('```bash\ngit push origin "$C:refs/heads/main"\nA=   # fill in\nB=1\ngit push "${C}:refs"\n```\n'), ["$C:r", "A=   # fill in"])


if __name__ == "__main__":
    unittest.main()
