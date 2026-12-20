#!/usr/bin/env bash
# Stages and publishes one GitHub release per plugin, tagged <plugin>-v<version>,
# with one ZIP per skill and generated notes. A plugin whose tag already has a
# release is skipped, so a rerun publishes only what is missing.
#
# Nothing is published until everything is staged: the whole catalog is built
# and validated first, then every pending plugin is packaged and its notes are
# written. Any failure stops the script before the first release is created.
#
# Usage: scripts/release-plugins.sh [--dry-run] <stage-dir> <plugin> [<plugin> ...]
#
# --dry-run stages everything and prints what would be published. It never
# calls gh, so it does not know which tags already exist.
#
# Environment: RELEASE_TARGET (the commit to tag, default HEAD) and
# GITHUB_REPOSITORY (owner/repo, used in the notes). Run from the repository root.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

fail() {
  echo "error: $1" >&2
  exit 1
}

read_version() {
  python3 -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["version"])' "$1"
}

main() {
  local is_dry_run=0
  if [ "${1:-}" = "--dry-run" ]; then
    is_dry_run=1
    shift
  fi

  local stage_dir="${1:-}"
  if [ -z "$stage_dir" ] || [ "$#" -lt 2 ]; then
    fail "usage: release-plugins.sh [--dry-run] <stage-dir> <plugin> [<plugin> ...]"
  fi
  shift

  local pending=()
  local tags=()
  local plugin manifest version tag
  for plugin in "$@"; do
    manifest="plugins/$plugin/.claude-plugin/plugin.json"
    if [ ! -f "$manifest" ] || [ ! -d "plugins/$plugin/skills" ]; then
      echo "Skipping $plugin (no plugin.json or no skills folder)"
      continue
    fi
    version="$(read_version "$manifest")"
    tag="$plugin-v$version"
    if [ "$is_dry_run" -eq 0 ] && gh release view "$tag" > /dev/null 2>&1; then
      echo "Release $tag already exists, skipping"
      continue
    fi
    pending+=("$plugin")
    tags+=("$tag")
  done

  if [ "${#pending[@]}" -eq 0 ]; then
    echo "Nothing to release"
    return
  fi

  rm -rf "$stage_dir"
  mkdir -p "$stage_dir"
  python3 "$SCRIPT_DIR/build_skills.py" build "$stage_dir/catalog" > /dev/null || fail "the catalog does not build; nothing was published"
  for plugin in "${pending[@]}"; do
    bash "$SCRIPT_DIR/package-skills.sh" "plugins/$plugin" "$stage_dir/$plugin" || fail "$plugin does not package; nothing was published"
    python3 "$SCRIPT_DIR/build_skills.py" release-notes "$plugin" > "$stage_dir/$plugin.notes.md" || fail "$plugin has no release notes; nothing was published"
  done

  local index
  for index in "${!pending[@]}"; do
    plugin="${pending[$index]}"
    tag="${tags[$index]}"
    if [ "$is_dry_run" -eq 1 ]; then
      echo "dry-run: would publish $tag with $(cd "$stage_dir/$plugin" && echo *.zip)"
      continue
    fi
    gh release create "$tag" "$stage_dir/$plugin"/*.zip \
      --title "$plugin v${tag#"$plugin"-v}" \
      --notes-file "$stage_dir/$plugin.notes.md" \
      --target "${RELEASE_TARGET:-HEAD}"
    echo "Published $tag"
  done
}

main "$@"
