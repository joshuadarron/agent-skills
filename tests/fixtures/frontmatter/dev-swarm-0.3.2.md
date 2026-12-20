---
name: dev-swarm
description: Use when a development task might benefit from parallel agents: decides whether to fan out, then plans, runs worktree workers, gates, reviews and integrates through a file-based ledger.
allowed-tools: Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/swarm.py" *)
---
