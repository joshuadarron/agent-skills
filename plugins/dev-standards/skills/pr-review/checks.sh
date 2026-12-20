#!/usr/bin/env bash
# Deterministic PR checks. Prints BLOCKING:, NIT:, INFO:, OK: or UNKNOWN: lines.
#
# UNKNOWN: means a check could not be decided: gh is missing, not signed in,
# cannot read the pull request, or a call failed. An undecided check is never
# printed as OK.
#
# Usage: checks.sh <pr-number-or-url>
# Run it from the repository the pull request belongs to, or pass a URL.
#
# Exit code: 0 when the checks a verdict depends on (merge conflicts, CI) were
# decided, 2 for a usage error, 3 when one of them is UNKNOWN.

set -uo pipefail

EXIT_USAGE=2
EXIT_UNKNOWN=3

pr="${1:-}"
if [ -z "$pr" ]; then
  echo "Usage: checks.sh <pr-number-or-url>" >&2
  exit "$EXIT_USAGE"
fi

verdict_is_blocked=0

# Prints an UNKNOWN line for a check that could not be decided.
unknown() {
  echo "UNKNOWN: $1"
}

# Prerequisites. Nothing below can be decided without them.
if ! command -v gh > /dev/null 2>&1; then
  unknown "The gh CLI is not installed or not on PATH. No check ran."
  exit "$EXIT_UNKNOWN"
fi
if ! gh auth status > /dev/null 2>&1; then
  unknown "gh is not signed in (gh auth status failed). No check ran."
  exit "$EXIT_UNKNOWN"
fi
if ! gh pr view "$pr" --json number --jq '.number' > /dev/null 2>&1; then
  unknown "gh cannot read pull request $pr from this folder: wrong repository, no access, or no such pull request. No check ran."
  exit "$EXIT_UNKNOWN"
fi

# Path patterns that count as UI changes. Adjust per repo.
ui_pattern='\.(tsx|jsx|vue|svelte|css|scss|sass|less|html)$|/(components|ui|styles|pages|views|assets|public)/|\.(svg|png|jpg|jpeg|gif|webp)$'

# Merge conflicts
if ! mergeable=$(gh pr view "$pr" --json mergeable --jq '.mergeable'); then
  unknown "Merge conflicts: gh could not read the mergeable state."
  verdict_is_blocked=1
elif [ "$mergeable" = "CONFLICTING" ]; then
  echo "BLOCKING: Merge conflicts with the base branch. Rebase or merge the base branch and resolve them."
elif [ "$mergeable" = "MERGEABLE" ]; then
  echo "OK: No merge conflicts."
else
  unknown "GitHub has not computed mergeability yet. Re-run this check before submitting."
  verdict_is_blocked=1
fi

# Branch up to date with the base branch
if ! details=$(gh pr view "$pr" --json baseRefName,headRefOid,url --jq '"\(.baseRefName) \(.headRefOid) \(.url)"'); then
  unknown "Branch freshness: gh could not read the base branch."
else
  read -r base head_sha pr_url <<< "$details"
  repo=$(echo "$pr_url" | sed -E 's#https://[^/]+/([^/]+/[^/]+)/pull/.*#\1#')
  behind=$(gh api "repos/$repo/compare/$base...$head_sha" --jq '.behind_by' 2> /dev/null || true)
  if [ -z "$behind" ]; then
    echo "INFO: Could not determine whether the branch is behind $base."
  elif [ "$behind" -gt 0 ]; then
    echo "NIT: Branch is $behind commit(s) behind $base. Update it with the base branch."
  else
    echo "OK: Branch is up to date with $base."
  fi
fi

# Linked issue
if ! issues=$(gh pr view "$pr" --json closingIssuesReferences --jq '[.closingIssuesReferences[].number] | join(" ")'); then
  unknown "Linked issue: gh could not read the closing references."
elif [ -z "$issues" ]; then
  echo "NIT: No linked issue. Link one with a closing keyword in the PR body (for example: Closes #123)."
else
  echo "OK: Linked issue(s): $issues"
fi

# CI status
if ! failing=$(gh pr view "$pr" --json statusCheckRollup --jq '[.statusCheckRollup[] | select(.conclusion == "FAILURE" or .conclusion == "CANCELLED" or .conclusion == "TIMED_OUT" or .state == "FAILURE" or .state == "ERROR") | (.name // .context)] | join(", ")'); then
  unknown "CI status: gh could not read the checks."
  verdict_is_blocked=1
else
  if [ -n "$failing" ]; then
    echo "BLOCKING: CI checks failing: $failing"
  else
    echo "OK: No failing CI checks."
  fi
  pending=$(gh pr view "$pr" --json statusCheckRollup --jq '[.statusCheckRollup[] | select(.status == "IN_PROGRESS" or .status == "QUEUED" or .state == "PENDING") | (.name // .context)] | join(", ")' || true)
  if [ -n "$pending" ]; then
    echo "INFO: CI checks still running: $pending"
  fi
fi

# UI changes without screenshots
if ! files=$(gh pr view "$pr" --json files --jq '.files[].path'); then
  unknown "UI screenshots: gh could not read the changed files."
else
  ui_files=$(echo "$files" | grep -E "$ui_pattern" || true)
  if [ -n "$ui_files" ]; then
    if ! body=$(gh pr view "$pr" --json body --jq '.body'); then
      unknown "UI screenshots: gh could not read the PR body."
    else
      has_image=$(echo "$body" | grep -Ei '!\[|<img|user-attachments|\.(png|jpe?g|gif|webp)' || true)
      if [ -z "$has_image" ]; then
        echo "NIT: UI files changed with no screenshots in the PR body. Add before and after screenshots. Files:"
        echo "$ui_files" | sed 's/^/  - /'
      else
        echo "OK: UI files changed and the PR body includes images."
      fi
    fi
  fi
fi

# Size, as a signal for the scope check
if ! stats=$(gh pr view "$pr" --json additions,deletions,changedFiles --jq '"\(.additions) \(.deletions) \(.changedFiles)"'); then
  unknown "Size: gh could not read the diff statistics."
else
  read -r additions deletions changed <<< "$stats"
  echo "INFO: Size: +$additions -$deletions across $changed files."
  if [ $((additions + deletions)) -gt 800 ]; then
    echo "INFO: Over 800 changed lines. Evaluate whether it should be split (should-fix, not blocking)."
  fi
fi

if [ "$verdict_is_blocked" -eq 1 ]; then
  exit "$EXIT_UNKNOWN"
fi
