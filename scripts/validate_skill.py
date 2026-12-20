#!/usr/bin/env python3
"""Validates skill folders against the Agent Skills format and AGENTS.md sections 4 and 5.

The frontmatter is parsed as YAML with a safe loader, so a value a real parser
rejects (for example an unquoted description containing ": ") fails here too.
Duplicate keys, explicit tags, anchors and aliases are refused. On top of the
parse, the script checks the complete mapping: required strings, naming and
length rules, folder and name equality, allowed fields, metadata string
values, capability declarations, links to bundled files, and that no two
skills on the command line share a name. It also keeps the em-dash rule.

Usage: scripts/validate_skill.py <skill-dir> [<skill-dir> ...]

Needs PyYAML (pip install -r requirements-dev.txt).

Prints one line per problem to stderr as
`error: <file>: line <n>: <field>: <message>`, leaving out the line and the
field when there is none. Exit code 0 means every skill passed, 1 means at
least one problem was found, 2 means the script could not run.
"""

import pathlib
import re
import sys

try:
    import yaml
except ImportError:
    yaml = None

ALLOWED_KEYS = ["name", "description", "license", "compatibility", "metadata", "allowed-tools"]
STRING_KEYS = ["name", "description", "license", "compatibility", "allowed-tools"]
OPTIONAL_STRING_KEYS = ["license", "compatibility", "allowed-tools"]
CAPABILITIES = [
    "shell",
    "python3",
    "git",
    "worktrees",
    "subagents",
    "gh",
    "web-search",
    "second-model",
    "chat-history",
    "github",
    "calendar",
    "drive",
    "gmail",
    "slack",
    "notion",
]
REQUIRES_SUFFIX = "-requires"
FALLBACK_KEY = "fallback"
NAME_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
XML_TAG_PATTERN = re.compile(r"<[^>]+>")
LINK_PATTERN = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
SKILL_DIR_REFERENCE_PATTERN = re.compile(r"\$\{CLAUDE_SKILL_DIR\}/([A-Za-z0-9_./-]+)")
SKILL_DIR_VARIABLE = "${CLAUDE_SKILL_DIR}"
SCHEME_PATTERN = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
MAX_NAME_LENGTH = 64
MAX_DESCRIPTION_LENGTH = 1024
MAX_COMPATIBILITY_LENGTH = 500
STRING_TAG = "tag:yaml.org,2002:str"
NULL_TAG = "tag:yaml.org,2002:null"
EM_DASH = "\u2014"
DELIMITER = "---"
FENCE = "```"
SKILL_FILE_NAME = "SKILL.md"
FIRST_FRONTMATTER_LINE = 2
EXIT_PROBLEMS = 1
EXIT_CANNOT_RUN = 2
MISSING_YAML_MESSAGE = "PyYAML is not installed. Run: pip install -r requirements-dev.txt"


def main():
    """Validates every skill folder named on the command line."""
    skill_dirs = sys.argv[1:]
    if not skill_dirs:
        print("usage: validate_skill.py <skill-dir> [<skill-dir> ...]", file=sys.stderr)
        sys.exit(EXIT_CANNOT_RUN)
    if yaml is None:
        print(f"error: {MISSING_YAML_MESSAGE}", file=sys.stderr)
        sys.exit(EXIT_CANNOT_RUN)

    paths = []
    for skill_dir in skill_dirs:
        paths.append(pathlib.Path(skill_dir))
    problems = find_catalog_problems(paths)

    for problem in problems:
        print(f"error: {problem}", file=sys.stderr)
    if problems:
        sys.exit(EXIT_PROBLEMS)


def find_catalog_problems(skill_dirs):
    """Returns every problem with a set of skill folders, including names used twice."""
    problems = []
    folders_by_name = {}
    for skill_dir in skill_dirs:
        problems.extend(find_skill_problems(skill_dir))
        folders_by_name.setdefault(skill_dir.name, []).append(skill_dir)

    for name in sorted(folders_by_name):
        folders = folders_by_name[name]
        if len(folders) > 1:
            listed = ", ".join(str(folder) for folder in folders)
            problems.append(f"skill name '{name}' is used by more than one folder: {listed}")
    return problems


def find_skill_problems(skill_dir):
    """Returns every problem with one skill folder."""
    skill_file = skill_dir / SKILL_FILE_NAME
    if not skill_file.is_file():
        return [f"{skill_dir} has no SKILL.md"]

    text = skill_file.read_text(encoding="utf-8")
    frontmatter, problems = read_frontmatter(skill_file, text)
    if frontmatter is not None:
        problems.extend(find_frontmatter_problems(skill_file, skill_dir.name, frontmatter))
    problems.extend(find_em_dashes(skill_dir))
    problems.extend(find_resource_problems(skill_dir))
    return problems


def read_skill_fields(skill_dir):
    """Returns a valid skill's frontmatter as plain strings, with metadata as a dict of strings."""
    text = (skill_dir / SKILL_FILE_NAME).read_text(encoding="utf-8")
    frontmatter, problems = read_frontmatter(skill_dir / SKILL_FILE_NAME, text)
    if frontmatter is None or problems:
        raise ValueError("; ".join(problems))

    fields = {"metadata": {}}
    for key in STRING_KEYS:
        if key in frontmatter:
            fields[key] = frontmatter[key].value.strip()
    if "metadata" in frontmatter:
        for key_node, value_node in frontmatter["metadata"].value:
            fields["metadata"][key_node.value] = value_node.value.strip()
    return fields


def describe(path, line, field, message):
    """Formats one problem with the file and, when known, the line and the field."""
    parts = [str(path)]
    if line:
        parts.append(f"line {line}")
    if field:
        parts.append(field)
    parts.append(message)
    return ": ".join(parts)


def read_frontmatter(skill_file, text):
    """Parses the frontmatter into a dict of key to YAML node, or returns None with the reasons it cannot."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != DELIMITER:
        return None, [describe(skill_file, 1, "", "does not start with a --- frontmatter line")]

    closing_index = find_closing_line(lines)
    if closing_index == -1:
        return None, [describe(skill_file, 1, "", "frontmatter is never closed with a --- line")]

    source = "\n".join(lines[1:closing_index]) + "\n"
    try:
        problems = find_unsupported_tokens(skill_file, source)
        if problems:
            return None, problems
        root = yaml.compose(source, Loader=yaml.SafeLoader)
    except yaml.YAMLError as error:
        return None, [describe_yaml_error(skill_file, error)]

    if not isinstance(root, yaml.MappingNode):
        return None, [describe(skill_file, FIRST_FRONTMATTER_LINE, "", "frontmatter must be a mapping of key: value pairs")]
    return read_mapping(skill_file, root, "")


def find_closing_line(lines):
    """Returns the index of the line that closes the frontmatter, or -1."""
    for index in range(1, len(lines)):
        if lines[index].strip() == DELIMITER:
            return index
    return -1


def find_unsupported_tokens(skill_file, source):
    """Returns a problem for each explicit tag, anchor or alias in the frontmatter."""
    labels = {yaml.TagToken: "an explicit tag", yaml.AnchorToken: "an anchor", yaml.AliasToken: "an alias"}
    problems = []
    for token in yaml.scan(source, Loader=yaml.SafeLoader):
        label = labels.get(type(token), "")
        if label:
            problems.append(describe(skill_file, file_line(token.start_mark), "", f"frontmatter uses {label}, which is not supported. Use plain keys and quoted strings."))
    return problems


def describe_yaml_error(skill_file, error):
    """Formats a YAML parse error with its line and a hint for the usual cause."""
    line = 0
    mark = getattr(error, "problem_mark", None)
    if mark is not None:
        line = file_line(mark)
    reason = getattr(error, "problem", None) or str(error)
    return describe(skill_file, line, "", f"frontmatter is not valid YAML ({reason}). A value that contains ': ' or starts with a special character must be quoted or folded with >-.")


def file_line(mark):
    """Converts a YAML mark inside the frontmatter to a line number in the file."""
    return mark.line + FIRST_FRONTMATTER_LINE


def read_mapping(skill_file, mapping, parent):
    """Returns a mapping node's pairs as a dict, with a problem for each bad or repeated key."""
    pairs = {}
    problems = []
    for key_node, value_node in mapping.value:
        line = file_line(key_node.start_mark)
        if not isinstance(key_node, yaml.ScalarNode) or key_node.tag != STRING_TAG:
            problems.append(describe(skill_file, line, parent, "every key must be a plain string"))
            continue
        key = key_node.value
        if key in pairs:
            problems.append(describe(skill_file, line, parent, f"sets '{key}' twice"))
            continue
        pairs[key] = value_node
    return pairs, problems


def find_frontmatter_problems(skill_file, folder_name, frontmatter):
    """Checks the keys, every field's type, the name, the description and the metadata."""
    problems = []
    for key in frontmatter:
        if key not in ALLOWED_KEYS:
            problems.append(describe(skill_file, file_line(frontmatter[key].start_mark), key, f"'{key}' is not an allowed frontmatter key. Allowed: {', '.join(ALLOWED_KEYS)}"))

    strings = {}
    for key in STRING_KEYS:
        if key in frontmatter:
            value, problem = read_string(skill_file, key, frontmatter[key])
            strings[key] = value
            if problem:
                problems.append(problem)

    problems.extend(find_name_problems(skill_file, folder_name, frontmatter, strings))
    problems.extend(find_description_problems(skill_file, frontmatter, strings))
    problems.extend(find_optional_string_problems(skill_file, frontmatter, strings))
    if "metadata" in frontmatter:
        problems.extend(find_metadata_problems(skill_file, frontmatter["metadata"]))
    return problems


def read_string(skill_file, key, node):
    """Returns a field's string value, or None with a problem when it is another type."""
    line = file_line(node.start_mark)
    if not isinstance(node, yaml.ScalarNode):
        return None, describe(skill_file, line, key, "must be a string, found a list or a mapping")
    if node.tag == NULL_TAG:
        return "", ""
    if node.tag != STRING_TAG:
        kind = node.tag.rsplit(":", 1)[-1]
        return None, describe(skill_file, line, key, f"must be a string, found {kind}. Quote the value.")
    return node.value.strip(), ""


def find_name_problems(skill_file, folder_name, frontmatter, strings):
    """Checks that the name is present, well formed and equal to the folder name."""
    name = strings.get("name", "")
    if name is None:
        return []
    line = 0
    if "name" in frontmatter:
        line = file_line(frontmatter["name"].start_mark)
    if not name:
        return [describe(skill_file, line, "name", "has no name in its frontmatter")]
    if not NAME_PATTERN.match(name) or len(name) > MAX_NAME_LENGTH:
        return [describe(skill_file, line, "name", f"name must be lowercase letters, digits and single hyphens, at most {MAX_NAME_LENGTH} characters")]
    if name != folder_name:
        return [describe(skill_file, line, "name", f"declares name '{name}' but its folder is '{folder_name}'")]
    return []


def find_description_problems(skill_file, frontmatter, strings):
    """Checks that the description is present, short enough and free of XML tags."""
    description = strings.get("description", "")
    if description is None:
        return []
    line = 0
    if "description" in frontmatter:
        line = file_line(frontmatter["description"].start_mark)
    if not description:
        return [describe(skill_file, line, "description", "has no description in its frontmatter")]
    if len(description) > MAX_DESCRIPTION_LENGTH:
        return [describe(skill_file, line, "description", f"description is {len(description)} characters; the limit is {MAX_DESCRIPTION_LENGTH}")]
    if XML_TAG_PATTERN.search(description):
        return [describe(skill_file, line, "description", "description contains an XML tag, which the Claude app rejects")]
    return []


def find_optional_string_problems(skill_file, frontmatter, strings):
    """Checks that the optional string fields, when set, are non-empty and within their limits."""
    problems = []
    for key in OPTIONAL_STRING_KEYS:
        if key not in frontmatter or strings.get(key) is None:
            continue
        line = file_line(frontmatter[key].start_mark)
        if not strings[key]:
            problems.append(describe(skill_file, line, key, "is set but empty. Give it a value or remove the key."))
    compatibility = strings.get("compatibility") or ""
    if len(compatibility) > MAX_COMPATIBILITY_LENGTH:
        problems.append(describe(skill_file, file_line(frontmatter["compatibility"].start_mark), "compatibility", f"compatibility is {len(compatibility)} characters; the limit is {MAX_COMPATIBILITY_LENGTH}"))
    return problems


def find_metadata_problems(skill_file, node):
    """Checks that metadata maps strings to strings and that capability declarations are well formed."""
    if not isinstance(node, yaml.MappingNode):
        return [describe(skill_file, file_line(node.start_mark), "metadata", "must be a mapping of string keys to string values")]

    pairs, problems = read_mapping(skill_file, node, "metadata")
    values = {}
    for key in pairs:
        value, problem = read_string(skill_file, f"metadata.{key}", pairs[key])
        if problem:
            problems.append(problem)
            continue
        values[key] = value

    has_requirement = False
    for key in values:
        if not key.endswith(REQUIRES_SUFFIX):
            continue
        has_requirement = True
        line = file_line(pairs[key].start_mark)
        for capability in split_capabilities(values[key]):
            if capability not in CAPABILITIES:
                problems.append(describe(skill_file, line, f"metadata.{key}", f"'{capability}' is not a known capability. Known: {', '.join(CAPABILITIES)}"))
    if has_requirement and not values.get(FALLBACK_KEY):
        problems.append(describe(skill_file, file_line(node.start_mark), "metadata", "declares a -requires key but no fallback. Say what the skill does when the capabilities are missing."))
    return problems


def split_capabilities(value):
    """Splits a comma-separated capability list into its trimmed items."""
    capabilities = []
    for item in value.split(","):
        if item.strip():
            capabilities.append(item.strip())
    return capabilities


def find_em_dashes(skill_dir):
    """Returns a problem for each Markdown file in the skill that uses an em-dash."""
    problems = []
    for path in sorted(skill_dir.rglob("*.md")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if EM_DASH in line:
                problems.append(describe(path, number, "", "uses an em-dash; AGENTS.md section 5 forbids them"))
                break
    return problems


def find_resource_problems(skill_dir):
    """Returns a problem for each link or script path that leaves the skill folder or names a missing file."""
    problems = []
    root = skill_dir.resolve()
    for path in sorted(skill_dir.rglob("*")):
        if path.is_symlink() and not is_inside(path.resolve(), root):
            problems.append(describe(path, 0, "", "is a link that points outside the skill folder"))
    for path in sorted(skill_dir.rglob("*.md")):
        if path.is_symlink():
            continue
        problems.extend(find_markdown_resource_problems(skill_dir, root, path))
    return problems


def find_markdown_resource_problems(skill_dir, root, path):
    """Checks the relative links and the skill-folder script paths in one Markdown file."""
    problems = []
    is_fenced = False
    is_skill_file = path.parent == skill_dir and path.name == SKILL_FILE_NAME
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        for match in SKILL_DIR_REFERENCE_PATTERN.finditer(line):
            problem = check_target(root, root / match.group(1).rstrip("."))
            if problem:
                problems.append(describe(path, number, "", f"names {match.group(0)}, which {problem}"))
        if SKILL_DIR_VARIABLE in line and not is_skill_file:
            problems.append(describe(path, number, "", f"uses {SKILL_DIR_VARIABLE}, which is only substituted in SKILL.md. Put the full command in SKILL.md."))
        if line.strip().startswith(FENCE):
            is_fenced = not is_fenced
            continue
        if is_fenced:
            continue
        for match in LINK_PATTERN.finditer(line):
            target = match.group(1).split("#", 1)[0]
            if not target or SCHEME_PATTERN.match(target):
                continue
            problem = check_target(root, path.parent / target)
            if problem:
                problems.append(describe(path, number, "", f"links to {match.group(1)}, which {problem}"))
    return problems


def check_target(root, target):
    """Returns why a referenced path is unusable, or an empty string when it is fine."""
    resolved = target.resolve()
    if not is_inside(resolved, root):
        return "is outside the skill folder. A skill ships only its own folder."
    if not resolved.exists():
        return "does not exist in the skill folder"
    return ""


def is_inside(path, root):
    """Returns whether a resolved path is the root folder or somewhere under it."""
    return path == root or root in path.parents


if __name__ == "__main__":
    main()
