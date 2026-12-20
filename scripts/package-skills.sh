#!/usr/bin/env bash
# Validates every skill in a plugin and packages each one as a ZIP that
# claude.ai and other Agent Skills hosts accept (the skill folder is the root
# of the archive).
#
# The work is done by build_skills.py: every skill is validated, written in
# its portable form, archived and read back in a staging folder before any
# archive reaches the output folder, so a failure leaves no partial output.
# Existing .zip files in the output folder are removed first, so the folder
# holds exactly the plugin's current skills; other files there are left alone.
#
# Usage: scripts/package-skills.sh <plugin-dir> <out-dir>
#
# For the whole catalog, one collection or one skill, see
# scripts/build_skills.py build.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

fail() {
  echo "error: $1" >&2
  exit 1
}

main() {
  local plugin_dir="${1:-}"
  local out_dir="${2:-}"

  if [ -z "$plugin_dir" ] || [ -z "$out_dir" ]; then
    fail "usage: package-skills.sh <plugin-dir> <out-dir>"
  fi

  python3 "$SCRIPT_DIR/build_skills.py" package-plugin "$plugin_dir" "$out_dir"
}

main "$@"
