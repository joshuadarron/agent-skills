#!/usr/bin/env python3
"""Validates skill folders against the rules in AGENTS.md section 4 and 5.

Checks that SKILL.md exists, that its frontmatter is a closed block of
single-line `key: value` pairs using only the keys the Claude app accepts,
that `name` matches the folder and `description` is non-empty, and that no
Markdown file in the skill uses an em-dash.

Usage: scripts/validate_skill.py <skill-dir> [<skill-dir> ...]

Prints one line per problem to stderr. Exit code 0 means every skill passed,
1 means at least one problem was found.
"""

import pathlib
import re
import sys

ALLOWED_KEYS = ["name", "description", "license", "compatibility", "metadata", "allowed-tools"]
NESTED_KEYS = ["metadata"]
NAME_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
KEY_LINE_PATTERN = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*):(.*)$")
XML_TAG_PATTERN = re.compile(r"<[^>]+>")
MAX_NAME_LENGTH = 64
MAX_DESCRIPTION_LENGTH = 1024
EM_DASH = "\u2014"
DELIMITER = "---"


def main():
    """Validates every skill folder named on the command line."""
    skill_dirs = sys.argv[1:]
    if not skill_dirs:
        print("usage: validate_skill.py <skill-dir> [<skill-dir> ...]", file=sys.stderr)
        sys.exit(2)

    problems = []
    for skill_dir in skill_dirs:
        problems.extend(find_skill_problems(pathlib.Path(skill_dir)))

    for problem in problems:
        print(f"error: {problem}", file=sys.stderr)
    if problems:
        sys.exit(1)


def find_skill_problems(skill_dir):
    """Returns every problem with one skill folder."""
    skill_file = skill_dir / "SKILL.md"
    if not skill_file.is_file():
        return [f"{skill_dir} has no SKILL.md"]

    text = skill_file.read_text(encoding="utf-8")
    frontmatter, problems = read_frontmatter(skill_file, text)
    if frontmatter is not None:
        problems.extend(find_frontmatter_problems(skill_file, skill_dir.name, frontmatter))
    problems.extend(find_em_dashes(skill_dir))
    return problems


def read_frontmatter(skill_file, text):
    """Parses the frontmatter block into a dict, or returns None with the reason it cannot."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != DELIMITER:
        return None, [f"{skill_file} does not start with a --- frontmatter line"]

    closing_index = find_closing_line(lines)
    if closing_index == -1:
        return None, [f"{skill_file} frontmatter is never closed with a --- line"]

    frontmatter = {}
    problems = []
    current_key = ""
    for number, line in enumerate(lines[1:closing_index], start=2):
        if not line.strip():
            continue
        if line[0] in " \t":
            if current_key not in NESTED_KEYS:
                problems.append(f"{skill_file} line {number} is indented under '{current_key}', which takes a single-line value")
            continue
        match = KEY_LINE_PATTERN.match(line)
        if match is None:
            problems.append(f"{skill_file} line {number} is not a key: value line")
            continue
        key = match.group(1)
        if key in frontmatter:
            problems.append(f"{skill_file} sets '{key}' twice")
        frontmatter[key] = unquote(match.group(2).strip())
        current_key = key
    return frontmatter, problems


def find_closing_line(lines):
    """Returns the index of the line that closes the frontmatter, or -1."""
    for index in range(1, len(lines)):
        if lines[index].strip() == DELIMITER:
            return index
    return -1


def unquote(value):
    """Strips one pair of matching single or double quotes from a value."""
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def find_frontmatter_problems(skill_file, folder_name, frontmatter):
    """Checks the keys, the name and the description."""
    problems = []
    for key in frontmatter:
        if key not in ALLOWED_KEYS:
            problems.append(f"{skill_file}: '{key}' is not an allowed frontmatter key. Allowed: {', '.join(ALLOWED_KEYS)}")

    name = frontmatter.get("name", "")
    if not name:
        problems.append(f"{skill_file} has no name in its frontmatter")
    elif name != folder_name:
        problems.append(f"{skill_file} declares name '{name}' but its folder is '{folder_name}'")
    elif not NAME_PATTERN.match(name) or len(name) > MAX_NAME_LENGTH:
        problems.append(f"{skill_file}: name must be lowercase letters, digits and hyphens, at most {MAX_NAME_LENGTH} characters")

    description = frontmatter.get("description", "")
    if not description:
        problems.append(f"{skill_file} has no description in its frontmatter")
    elif len(description) > MAX_DESCRIPTION_LENGTH:
        problems.append(f"{skill_file}: description is {len(description)} characters; the limit is {MAX_DESCRIPTION_LENGTH}")
    elif XML_TAG_PATTERN.search(description):
        problems.append(f"{skill_file}: description contains an XML tag, which the Claude app rejects")
    return problems


def find_em_dashes(skill_dir):
    """Returns a problem for each Markdown file in the skill that uses an em-dash."""
    problems = []
    for path in sorted(skill_dir.rglob("*.md")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if EM_DASH in line:
                problems.append(f"{path} line {number} uses an em-dash; AGENTS.md section 5 forbids them")
                break
    return problems


if __name__ == "__main__":
    main()
