#!/usr/bin/env bash
# Validates every skill in a plugin and packages each one as a ZIP that
# claude.ai accepts (the skill folder is the root of the archive).
#
# Every skill is validated before any archive is written, so a failure leaves
# no partial output. Existing .zip files in the output folder are removed
# first, so the folder holds exactly the plugin's current skills; other files
# there are left alone.
#
# Usage: scripts/package-skills.sh <plugin-dir> <out-dir>

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

fail() {
  echo "error: $1" >&2
  exit 1
}

list_skill_dirs() {
  local plugin_dir="$1"
  local skill_dir
  for skill_dir in "$plugin_dir"/skills/*/; do
    if [ -d "$skill_dir" ]; then
      echo "${skill_dir%/}"
    fi
  done
}

clear_archives() {
  local out_dir="$1"
  local archive
  for archive in "$out_dir"/*.zip; do
    if [ -f "$archive" ]; then
      rm -f "$archive"
    fi
  done
}

package_skill() {
  local skill_dir="$1"
  local out_dir="$2"
  local folder_name
  folder_name="$(basename "$skill_dir")"
  local parent_dir
  parent_dir="$(dirname "$skill_dir")"

  (cd "$parent_dir" && zip -rq "$out_dir/$folder_name.zip" "$folder_name" -x '*.DS_Store')
  echo "packaged $out_dir/$folder_name.zip"
}

main() {
  local plugin_dir="${1:-}"
  local out_dir="${2:-}"

  if [ -z "$plugin_dir" ] || [ -z "$out_dir" ]; then
    fail "usage: package-skills.sh <plugin-dir> <out-dir>"
  fi

  if [ ! -d "$plugin_dir/skills" ]; then
    fail "$plugin_dir has no skills folder"
  fi

  local skill_dirs=()
  local skill_dir
  while IFS= read -r skill_dir; do
    skill_dirs+=("$skill_dir")
  done < <(list_skill_dirs "$plugin_dir")

  if [ "${#skill_dirs[@]}" -eq 0 ]; then
    fail "$plugin_dir/skills has no skill folders"
  fi

  python3 "$SCRIPT_DIR/validate_skill.py" "${skill_dirs[@]}" || fail "skill validation failed; nothing was packaged"

  mkdir -p "$out_dir"
  out_dir="$(cd "$out_dir" && pwd)"
  clear_archives "$out_dir"

  for skill_dir in "${skill_dirs[@]}"; do
    package_skill "$skill_dir" "$out_dir"
  done
}

main "$@"
