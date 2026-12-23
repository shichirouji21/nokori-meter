"""The shell commands that a document gives under a heading, to run them as a reader would."""

import re

from common import require

REPOSITORY = "shichirouji21/nokori-meter"
# Where the commands stand that the verification of a release runs.
BY_HAND = ("docs/installation.md", "### Release archive (by hand)")
PINNED = ("docs/installation.md", "### mise, a fixed version")
UNPINNED = ("README.md", "### Imperative (mise)")


def commands(text, heading):
    """The bash blocks of the section under exactly this heading."""
    lines = text.splitlines()
    require(lines.count(heading) == 1, "%d headings %r" % (lines.count(heading), heading))
    level = len(heading) - len(heading.lstrip("#"))
    section, fenced = [], False
    for line in lines[lines.index(heading) + 1:]:
        if not fenced and re.match(r"#{1,%d} " % level, line):
            break
        fenced ^= line.startswith("```")
        section.append(line)
    blocks = re.findall(r"^```bash\n(.*?)^```$", "\n".join(section) + "\n", re.M | re.S)
    require(blocks and all(b.strip() for b in blocks), "no commands under %r" % heading)
    return blocks


def for_repository(text, repository):
    """The commands with another repository in the place of the real one (a rehearsal), and nothing else changed."""
    require(REPOSITORY in text, "the commands do not name %s" % REPOSITORY)
    return text.replace(REPOSITORY, repository)
