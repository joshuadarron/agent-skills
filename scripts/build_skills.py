#!/usr/bin/env python3
"""Builds the portable skill catalog from the editable source in plugins/<collection>/skills/<name>/.

The source stays where the Claude marketplace installs it from. This script
generates what other Agent Skills hosts need:

    <out>/skills/<name>/      one flat, self-contained folder per skill
    <out>/archives/<name>.zip the same folder as an archive, the folder at its root
    <out>/catalog.json        name, description, collection, version, path,
                              capabilities by mode and fallback for every skill

A portable copy differs from its source in three ways, all applied here and
nowhere else: the frontmatter is rewritten as plain quoted YAML, the
Claude-only `allowed-tools` key moves to the catalog (it is recorded, never
granted), and `${CLAUDE_SKILL_DIR}` becomes `<skill-dir>` with a short section
saying how to resolve it.

Everything is built and checked in a staging folder first: the source is
validated, each portable copy is validated, each archive is read back,
compared with the copy and validated again. Only then does the output replace
what was there. Any problem leaves the output folder untouched and exits 1.

Usage:
    scripts/build_skills.py build <out-dir> [--collection <name> ...] [--skill <name> ...]
    scripts/build_skills.py package-plugin <plugin-dir> <out-dir>
    scripts/build_skills.py inventory [--json]
    scripts/build_skills.py release-notes <collection> [--repository <owner/repo>]

Every command but package-plugin takes --root <repository> (default: the
repository this script is in). Needs PyYAML (pip install -r requirements-dev.txt).
"""

import argparse
import hashlib
import json
import os
import pathlib
import shutil
import stat
import sys
import tempfile
import zipfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import validate_skill

MARKETPLACE_PATH = pathlib.Path(".claude-plugin") / "marketplace.json"
MANIFEST_PATH = pathlib.Path(".claude-plugin") / "plugin.json"
PLUGINS_DIRECTORY = "plugins"
SKILLS_DIRECTORY = "skills"
ARCHIVES_DIRECTORY = "archives"
VERIFY_DIRECTORY = "verify"
CATALOG_NAME = "catalog.json"
SKILL_FILE_NAME = "SKILL.md"
CATALOG_SCHEMA_VERSION = 1
DEFAULT_REPOSITORY = "joshuadarron/claude-plugins"
IGNORED_FILE_NAMES = [".DS_Store"]
IGNORED_DIRECTORY_NAMES = ["__pycache__"]
IGNORED_SUFFIXES = [".pyc"]
TEXT_SUFFIXES = [".md", ".py", ".sh", ".json", ".txt", ".yml", ".yaml", ".toml"]
SKILL_DIR_VARIABLE = "${CLAUDE_SKILL_DIR}"
SKILL_DIR_PLACEHOLDER = "<skill-dir>"
HOST_VARIABLE_MARKER = "CLAUDE_"
SKILL_FILES_SECTION = """
## Skill files

`<skill-dir>` in the commands above is the absolute path of the folder that holds this SKILL.md. Work it out once from where this file was loaded. Keep the quotes around the path, because it can contain spaces. Run every command with the target project as the working directory, and never `cd` into the skill folder. If you cannot work out the path, or the file it names is not there, stop the step that needs it and report the exact path you tried. Do not redo the script's steps by hand.
"""
TEXT_ONLY_MODE = "text"
REQUIRES_SUFFIX = "-requires"
FALLBACK_KEY = "fallback"
CLAUDE_CODE_HOST = "claude-code"
EXECUTABLE_MODE = 0o755
REGULAR_MODE = 0o644
PERMISSION_MASK = 0o777
ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)
ZIP_UNIX_SYSTEM = 3
ZIP_COMPRESSION_LEVEL = 9
ZIP_MODE_SHIFT = 16
EXIT_FAILED = 1
EXIT_CANNOT_RUN = 2


class BuildError(Exception):
    """Carries every problem that stopped a build, one per line of output."""

    def __init__(self, problems):
        super().__init__("; ".join(problems))
        self.problems = problems


def main():
    """Runs one command and exits 1 with one line per problem when it fails."""
    arguments = parse_arguments()
    if validate_skill.yaml is None:
        print(f"error: {validate_skill.MISSING_YAML_MESSAGE}", file=sys.stderr)
        sys.exit(EXIT_CANNOT_RUN)

    try:
        run_command(arguments)
    except BuildError as error:
        for problem in error.problems:
            print(f"error: {problem}", file=sys.stderr)
        print("error: nothing was packaged", file=sys.stderr)
        sys.exit(EXIT_FAILED)


def parse_arguments():
    """Defines the command line."""
    default_root = str(pathlib.Path(__file__).resolve().parent.parent)
    parser = argparse.ArgumentParser(description="Build portable skills, archives and the catalog.")
    commands = parser.add_subparsers(dest="command", required=True)

    build = commands.add_parser("build")
    build.add_argument("out_dir")
    build.add_argument("--collection", action="append", default=[])
    build.add_argument("--skill", action="append", default=[])
    build.add_argument("--root", default=default_root)

    package = commands.add_parser("package-plugin")
    package.add_argument("plugin_dir")
    package.add_argument("out_dir")

    inventory = commands.add_parser("inventory")
    inventory.add_argument("--json", action="store_true")
    inventory.add_argument("--root", default=default_root)

    notes = commands.add_parser("release-notes")
    notes.add_argument("collection")
    notes.add_argument("--repository", default=os.environ.get("GITHUB_REPOSITORY", "") or DEFAULT_REPOSITORY)
    notes.add_argument("--root", default=default_root)
    return parser.parse_args()


def run_command(arguments):
    """Dispatches to the command named on the command line."""
    if arguments.command == "package-plugin":
        package_plugin(pathlib.Path(arguments.plugin_dir), pathlib.Path(arguments.out_dir))
        return

    root = pathlib.Path(arguments.root).resolve()
    if arguments.command == "build":
        build_catalog(root, pathlib.Path(arguments.out_dir), arguments.collection, arguments.skill)
    if arguments.command == "inventory":
        print_inventory(root, arguments.json)
    if arguments.command == "release-notes":
        print(render_release_notes(root, arguments.collection, arguments.repository))


# Discovery


def discover_skills(root):
    """Returns the marketplace name and every skill, from the marketplace, the manifests and the folders."""
    marketplace = read_json(root / MARKETPLACE_PATH)
    problems = []
    skills = []
    listed_directories = []
    for entry in marketplace.get("plugins", []):
        directory = (root / entry.get("source", "")).resolve()
        listed_directories.append(directory)
        version, problem = read_collection_version(directory, entry.get("name", ""))
        if problem:
            problems.append(problem)
            continue
        for skill_dir in list_skill_dirs(directory):
            skills.append({"name": skill_dir.name, "collection": entry["name"], "version": version, "source": skill_dir})

    for directory in sorted((root / PLUGINS_DIRECTORY).glob("*")):
        if (directory / SKILLS_DIRECTORY).is_dir() and directory.resolve() not in listed_directories:
            problems.append(f"{directory} has skills but no entry in {MARKETPLACE_PATH.as_posix()}; it would be left out without a word")
    if problems:
        raise BuildError(problems)
    return marketplace.get("name", ""), skills


def read_collection_version(directory, name):
    """Returns a collection's version from its manifest, or a problem when the manifest does not fit the marketplace entry."""
    manifest_path = directory / MANIFEST_PATH
    if not manifest_path.is_file():
        return "", f"marketplace plugin '{name}' has no {MANIFEST_PATH.as_posix()} at {directory}"
    manifest = read_json(manifest_path)
    if manifest.get("name", "") != name:
        return "", f"{manifest_path} declares name '{manifest.get('name', '')}' but the marketplace lists it as '{name}'"
    version = manifest.get("version", "")
    if not isinstance(version, str) or not version:
        return "", f"{manifest_path} has no version"
    return version, ""


def read_json(path):
    """Reads a JSON file, or stops the build when it is missing or malformed."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise BuildError([f"{path} cannot be read as JSON: {error}"])


def list_skill_dirs(collection_dir):
    """Returns the skill folders of a collection, sorted by name."""
    skill_dirs = []
    for path in sorted((collection_dir / SKILLS_DIRECTORY).glob("*")):
        if path.is_dir():
            skill_dirs.append(path)
    return skill_dirs


def select_skills(skills, collections, names):
    """Returns the skills a build was asked for, or all of them when no filter was given."""
    problems = []
    for collection in collections:
        if not any(skill["collection"] == collection for skill in skills):
            problems.append(f"no collection named '{collection}'")
    for name in names:
        if not any(skill["name"] == name for skill in skills):
            problems.append(f"no skill named '{name}'")
    if problems:
        raise BuildError(problems)

    if not collections and not names:
        return skills
    selected = []
    for skill in skills:
        if skill["collection"] in collections or skill["name"] in names:
            selected.append(skill)
    return selected


# Commands


def build_catalog(root, out_dir, collections, names):
    """Builds the selected skills, archives and catalog in staging, then replaces the output."""
    marketplace, skills = discover_skills(root)
    selected = select_skills(skills, collections, names)
    require_valid([skill["source"] for skill in skills])

    out_dir.mkdir(parents=True, exist_ok=True)
    staging = pathlib.Path(tempfile.mkdtemp(prefix=".staging-", dir=out_dir.resolve().parent))
    try:
        entries = stage_skills(selected, staging)
        catalog = {"schema_version": CATALOG_SCHEMA_VERSION, "marketplace": marketplace, "skills": []}
        for skill, entry in zip(selected, entries):
            catalog["skills"].append(build_catalog_entry(skill, entry, marketplace))
        (staging / CATALOG_NAME).write_text(json.dumps(catalog, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        publish(staging, out_dir)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    for skill in selected:
        print(f"built {skill['collection']}/{skill['name']} {skill['version']}")
    print(f"catalog {out_dir / CATALOG_NAME} lists {len(selected)} skill(s)")


def package_plugin(plugin_dir, out_dir):
    """Packages every skill of one plugin folder as <out-dir>/<skill>.zip, replacing the archives there."""
    if not (plugin_dir / SKILLS_DIRECTORY).is_dir():
        raise BuildError([f"{plugin_dir} has no skills folder"])
    skill_dirs = list_skill_dirs(plugin_dir)
    if not skill_dirs:
        raise BuildError([f"{plugin_dir / SKILLS_DIRECTORY} has no skill folders"])
    require_valid(skill_dirs)

    skills = []
    for skill_dir in skill_dirs:
        skills.append({"name": skill_dir.name, "source": skill_dir})
    staging = pathlib.Path(tempfile.mkdtemp(prefix="package-skills-"))
    try:
        stage_skills(skills, staging)
        out_dir.mkdir(parents=True, exist_ok=True)
        for stale in sorted(out_dir.glob("*.zip")):
            stale.unlink()
        for skill in skills:
            archive_name = f"{skill['name']}.zip"
            shutil.move(str(staging / ARCHIVES_DIRECTORY / archive_name), str(out_dir / archive_name))
            print(f"packaged {out_dir / archive_name}")
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def print_inventory(root, as_json):
    """Prints every skill with its collection and version."""
    marketplace, skills = discover_skills(root)
    require_valid([skill["source"] for skill in skills])
    if as_json:
        rows = []
        for skill in skills:
            rows.append({"name": skill["name"], "collection": skill["collection"], "version": skill["version"]})
        print(json.dumps({"marketplace": marketplace, "skills": rows}, indent=2, sort_keys=True))
        return
    for skill in skills:
        print(f"{skill['collection']}/{skill['name']} {skill['version']}")
    collections = sorted({skill["collection"] for skill in skills})
    print(f"{len(skills)} skills in {len(collections)} collections ({marketplace})")


def require_valid(skill_dirs):
    """Stops the build when any skill folder fails validation."""
    problems = validate_skill.find_catalog_problems(skill_dirs)
    if problems:
        raise BuildError(problems)


# Staging


def stage_skills(skills, staging):
    """Writes, archives and verifies the portable copy of each skill, and returns one record per skill."""
    entries = []
    (staging / ARCHIVES_DIRECTORY).mkdir(parents=True)
    for skill in skills:
        destination = staging / SKILLS_DIRECTORY / skill["name"]
        files = write_portable_skill(skill["source"], destination)
        entries.append({"files": files, "fields": validate_skill.read_skill_fields(skill["source"])})

    staged_dirs = [staging / SKILLS_DIRECTORY / skill["name"] for skill in skills]
    problems = validate_skill.find_catalog_problems(staged_dirs)
    for staged_dir in staged_dirs:
        problems.extend(find_host_variables(staged_dir))
    if problems:
        raise BuildError(problems)

    for skill, entry in zip(skills, entries):
        archive = staging / ARCHIVES_DIRECTORY / f"{skill['name']}.zip"
        write_archive(skill["name"], staging / SKILLS_DIRECTORY / skill["name"], entry["files"], archive)
        verify_archive(skill["name"], entry["files"], archive, staging / VERIFY_DIRECTORY)
        entry["sha256"] = hash_bytes(archive.read_bytes())
    shutil.rmtree(staging / VERIFY_DIRECTORY, ignore_errors=True)
    return entries


def write_portable_skill(source, destination):
    """Copies one skill into the portable layout and returns each file's hash and mode by relative path."""
    files = {}
    seen = {}
    problems = []
    for path in list_source_files(source):
        relative = path.relative_to(source).as_posix()
        if relative.lower() in seen:
            problems.append(f"{path} and {seen[relative.lower()]} would be written to the same destination")
            continue
        seen[relative.lower()] = path

        content = read_portable_content(path, relative)
        mode = REGULAR_MODE
        if path.stat().st_mode & stat.S_IXUSR and os.name != "nt":
            mode = EXECUTABLE_MODE
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        target.chmod(mode)
        files[relative] = {"sha256": hash_bytes(content), "mode": mode}
    if problems:
        raise BuildError(problems)
    return files


def list_source_files(source):
    """Returns every file a skill ships, sorted, leaving out caches and editor debris."""
    paths = []
    for path in sorted(source.rglob("*")):
        relative_parts = path.relative_to(source).parts
        if any(part in IGNORED_DIRECTORY_NAMES for part in relative_parts):
            continue
        if not path.is_file() or path.name in IGNORED_FILE_NAMES or path.suffix in IGNORED_SUFFIXES:
            continue
        paths.append(path)
    return paths


def read_portable_content(path, relative):
    """Returns a source file's bytes as they ship: Unix line endings, and Markdown made host-neutral."""
    content = path.read_bytes()
    if path.suffix not in TEXT_SUFFIXES:
        return content
    text = content.decode("utf-8").replace("\r\n", "\n")
    if relative == SKILL_FILE_NAME:
        text = render_portable_skill_file(path.parent, text)
    return text.encode("utf-8")


def render_portable_skill_file(skill_dir, text):
    """Rewrites a SKILL.md with plain quoted frontmatter and host-neutral script paths."""
    fields = validate_skill.read_skill_fields(skill_dir)
    lines = text.split("\n")
    body = "\n".join(lines[validate_skill.find_closing_line(lines) + 1 :])
    if SKILL_DIR_VARIABLE in body:
        body = body.replace(SKILL_DIR_VARIABLE, SKILL_DIR_PLACEHOLDER).rstrip("\n") + "\n" + SKILL_FILES_SECTION
    return render_frontmatter(fields) + body


def render_frontmatter(fields):
    """Writes the portable frontmatter: every value a double-quoted string, no host-only keys."""
    lines = ["---", f"name: {fields['name']}", f"description: {quote(fields['description'])}"]
    for key in ["license", "compatibility"]:
        if fields.get(key):
            lines.append(f"{key}: {quote(fields[key])}")
    if fields["metadata"]:
        lines.append("metadata:")
        for key in sorted(fields["metadata"]):
            lines.append(f"  {key}: {quote(fields['metadata'][key])}")
    lines.append("---")
    return "\n".join(lines) + "\n"


def quote(value):
    """Returns a string as a double-quoted YAML scalar."""
    return json.dumps(value, ensure_ascii=False)


def find_host_variables(staged_dir):
    """Returns a problem for each portable file that still names a Claude-only variable."""
    problems = []
    for path in sorted(staged_dir.rglob("*")):
        if not path.is_file() or path.suffix not in TEXT_SUFFIXES:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if HOST_VARIABLE_MARKER in line:
                problems.append(f"{path}: line {number}: portable output still depends on a {HOST_VARIABLE_MARKER} variable")
    return problems


# Archives


def write_archive(name, staged_dir, files, archive):
    """Writes a skill folder as a ZIP whose bytes depend only on the file contents and modes."""
    with zipfile.ZipFile(archive, "w") as bundle:
        for relative in sorted(files):
            info = zipfile.ZipInfo(f"{name}/{relative}", date_time=ZIP_TIMESTAMP)
            info.create_system = ZIP_UNIX_SYSTEM
            info.external_attr = (stat.S_IFREG | files[relative]["mode"]) << ZIP_MODE_SHIFT
            info.compress_type = zipfile.ZIP_DEFLATED
            bundle.writestr(info, (staged_dir / relative).read_bytes(), compresslevel=ZIP_COMPRESSION_LEVEL)


def verify_archive(name, files, archive, verify_root):
    """Reads an archive back, compares names, contents and modes with the staged copy, and validates the extracted skill."""
    problems = []
    with zipfile.ZipFile(archive) as bundle:
        expected = sorted(f"{name}/{relative}" for relative in files)
        if sorted(bundle.namelist()) != expected:
            problems.append(f"{archive.name} does not hold exactly the skill's files")
        for info in bundle.infolist():
            relative = info.filename[len(name) + 1 :]
            if relative not in files:
                continue
            if hash_bytes(bundle.read(info)) != files[relative]["sha256"]:
                problems.append(f"{archive.name}: {relative} differs from the staged file")
            if (info.external_attr >> ZIP_MODE_SHIFT) & PERMISSION_MASK != files[relative]["mode"]:
                problems.append(f"{archive.name}: {relative} lost its file mode")
        if not problems:
            bundle.extractall(verify_root)
    if not problems:
        problems = validate_skill.find_catalog_problems([verify_root / name])
    if problems:
        raise BuildError(problems)


def hash_bytes(content):
    """Returns the SHA-256 of some bytes as hex."""
    return hashlib.sha256(content).hexdigest()


def publish(staging, out_dir):
    """Replaces the output's skills, archives and catalog with the verified staging copies."""
    for name in [SKILLS_DIRECTORY, ARCHIVES_DIRECTORY, CATALOG_NAME]:
        target = out_dir / name
        if target.is_dir():
            shutil.rmtree(target)
        if target.is_file():
            target.unlink()
        os.replace(staging / name, target)


# Catalog and release notes


def build_catalog_entry(skill, entry, marketplace):
    """Returns one skill's catalog record."""
    fields = entry["fields"]
    files = []
    for relative in sorted(entry["files"]):
        record = entry["files"][relative]
        files.append({"path": relative, "sha256": record["sha256"], "mode": format(record["mode"], "04o")})

    host = {"install": f"{skill['collection']}@{marketplace}"}
    if fields.get("allowed-tools"):
        host["allowed-tools"] = fields["allowed-tools"]
    return {
        "name": skill["name"],
        "description": fields["description"],
        "collection": skill["collection"],
        "version": skill["version"],
        "path": f"{SKILLS_DIRECTORY}/{skill['name']}",
        "archive": f"{ARCHIVES_DIRECTORY}/{skill['name']}.zip",
        "sha256": entry["sha256"],
        "license": fields.get("license", ""),
        "compatibility": fields.get("compatibility", ""),
        "capabilities": read_capabilities(fields["metadata"]),
        "fallback": fields["metadata"].get(FALLBACK_KEY, ""),
        "hosts": {CLAUDE_CODE_HOST: host},
        "files": files,
    }


def read_capabilities(metadata):
    """Returns what each mode of a skill needs from its host; a skill that declares nothing runs on text alone."""
    capabilities = {}
    for key in sorted(metadata):
        if key.endswith(REQUIRES_SUFFIX):
            capabilities[key[: -len(REQUIRES_SUFFIX)]] = validate_skill.split_capabilities(metadata[key])
    if not capabilities:
        capabilities[TEXT_ONLY_MODE] = []
    return capabilities


def render_release_notes(root, collection, repository):
    """Returns the release notes for one collection: its skills, what they need, and how to install them by host."""
    marketplace, skills = discover_skills(root)
    selected = select_skills(skills, [collection], [])
    require_valid([skill["source"] for skill in skills])

    lines = [f"## Skills in {collection} {selected[0]['version']}", "", "| Skill | Mode: needs from the host | Without it |", "|---|---|---|"]
    for skill in selected:
        fields = validate_skill.read_skill_fields(skill["source"])
        needs = []
        capabilities = read_capabilities(fields["metadata"])
        for mode in capabilities:
            needs.append(f"{mode}: {', '.join(capabilities[mode]) or 'nothing'}")
        lines.append(f"| `{skill['name']}` | {'; '.join(needs)} | {fields['metadata'].get(FALLBACK_KEY, '') or 'n/a'} |")

    lines.extend(
        [
            "",
            "## Install",
            "",
            "Each ZIP holds one skill folder in the Agent Skills format. A ZIP installs instructions and bundled files. It grants no tools: a skill that needs a shell, git, `gh`, web search or a connector uses what the host already allows, and says what it skipped when something is missing.",
            "",
            "- **Claude Code** (tested): `/plugin marketplace add " + repository + "` then `/plugin install " + collection + "@" + marketplace + "`.",
            "- **Claude app**: upload each ZIP under Plugins > Add > Upload plugin. In the older layout: Customize > Skills > + > Create skill > Upload a skill. Code execution and file creation must be on.",
            "- **ChatGPT** (not tested by this project): Plugins > Plugin Directory > Skills > Add > Upload from your computer, in a workspace whose admin allows skill uploads.",
            "- **Codex, Gemini CLI and other hosts that read `~/.agents/skills`** (not tested by this project): unzip a ZIP into that folder, or run `npx skills add " + repository + " --skill <name> -a codex -g`.",
            "- **API clients**: load `SKILL.md` as instructions and supply your own authorized tools.",
            "",
            "Per-host steps, smoke prompts, removal and what was verified: [docs/hosts.md](https://github.com/" + repository + "/blob/master/docs/hosts.md).",
        ]
    )
    return "\n".join(lines)


if __name__ == "__main__":
    main()
