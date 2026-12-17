#!/usr/bin/env python3
"""Checks that a plugin changed in a pull request carries a valid, higher version.

A removed plugin (its folder is gone) passes. A plugin folder without a
manifest fails, because the release job would otherwise skip it as removed.
A new plugin passes with any valid version. A changed plugin must have a
MAJOR.MINOR.PATCH version strictly higher than the one at the base commit.

Usage: scripts/check_plugin_version.py <plugin> <base-commit>

Run from the repository root. Prints one line. Exit code 0 means the check
passed, 1 means it failed.
"""

import json
import pathlib
import re
import subprocess
import sys

VERSION_PATTERN = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
GITHUB_ERROR_PREFIX = "::error file={path}::"


def main():
    """Runs the check for one plugin and exits with its result."""
    if len(sys.argv) != 3:
        print("usage: check_plugin_version.py <plugin> <base-commit>", file=sys.stderr)
        sys.exit(2)

    plugin, base = sys.argv[1], sys.argv[2]
    passed, message, path = check_plugin(plugin, base)
    if passed:
        print(message)
        return
    print(GITHUB_ERROR_PREFIX.format(path=path) + message)
    sys.exit(1)


def check_plugin(plugin, base):
    """Returns whether the plugin passes, the message to print, and the file it concerns."""
    plugin_dir = pathlib.Path("plugins") / plugin
    manifest_path = plugin_dir / ".claude-plugin" / "plugin.json"
    if not plugin_dir.exists():
        return True, f"{plugin} was removed", str(plugin_dir)
    if not manifest_path.is_file():
        return False, f"plugins/{plugin} still exists but has no .claude-plugin/plugin.json. Restore the manifest, or remove the whole folder.", str(manifest_path)

    head_version = read_version(manifest_path.read_text())
    if head_version is None:
        return False, f"{plugin}: the version in plugin.json is not a version. Use MAJOR.MINOR.PATCH, for example 1.2.0.", str(manifest_path)

    base_text = read_at_commit(base, manifest_path)
    if base_text is None:
        return True, f"{plugin} is new at {format_version(head_version)}", str(manifest_path)

    base_version = read_version(base_text)
    if base_version is not None and head_version == base_version:
        return False, f"{plugin} changed but its version is still {format_version(head_version)}. Bump the version in plugin.json.", str(manifest_path)
    if base_version is not None and head_version < base_version:
        return False, f"{plugin}: version {format_version(head_version)} must be higher than {format_version(base_version)}.", str(manifest_path)

    base_label = "an invalid version"
    if base_version is not None:
        base_label = format_version(base_version)
    return True, f"{plugin}: {base_label} -> {format_version(head_version)}", str(manifest_path)


def read_version(manifest_text):
    """Returns the manifest's version as a tuple of three integers, or None."""
    try:
        manifest = json.loads(manifest_text)
    except json.JSONDecodeError:
        return None
    if not isinstance(manifest, dict):
        return None
    version = manifest.get("version", None)
    if not isinstance(version, str):
        return None
    match = VERSION_PATTERN.match(version)
    if match is None:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def read_at_commit(commit, path):
    """Returns a file's text at a commit, or None when it does not exist there."""
    completed = subprocess.run(["git", "show", f"{commit}:{path.as_posix()}"], capture_output=True, text=True)
    if completed.returncode != 0:
        return None
    return completed.stdout


def format_version(version):
    """Formats a version tuple as MAJOR.MINOR.PATCH."""
    return ".".join(str(part) for part in version)


if __name__ == "__main__":
    main()
