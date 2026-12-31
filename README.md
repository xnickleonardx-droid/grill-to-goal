# Grill-to-Goal (Antigravity Plugin & Skill)

Combine an upfront `/grill-me` design interview with an autonomous multi-agent `/goal` build-verify-critique loop in Google Antigravity.

## What It Does

1. **Phase 1 — Discover, `/grill-me` Interview & Gate 1 (`goal_contract.md` + `rubric.md`)**
   - Silently scans your workspace first with a fast read-only `research` (`flash`) subagent so it never asks questions the codebase already answers.
   - Interviews you **one question at a time** (`ask_question`) with recommended options until scope, constraints, non-goals, deliverables, and verification criteria are crystal clear.
   - Locks a neutral **Goal Contract** and a **Frozen ~5-Parameter Rubric** (`5/7/9/10` anchors) and pauses for your approval.
2. **Phase 2 — Read-Only Architect & Gate 2 (`execution_plan.md` + `plan.json`)**
   - A read-only Architect chooses between a **single Builder** or **parallel specialist Builders** (with strictly disjoint `owned_paths` + an Integration pass), concrete verification commands, visual screenshot capture, model tiers, and guardrails.
   - Pauses for your `"Go"` (or `"/goal Go"` for additional harness-level overnight auditing).
3. **Phase 3 — Deterministic Autonomous `run_workflow` Loop (`scripts/goal_loop.py`)**
   - Python deterministically drives `Build → Objective Verification → Fresh Read-Only Blind Adversarial Critic` with strict JSON-schema integer `1–10` scoring (`≤ 7` cap on unverified claims) and zero history leakage.
   - **Automatic Dual-Critic Confirmation:** The first time Critic #1 scores all parameters `≥ 9/10`, Python automatically runs a **second independent blind Critic** with identical neutral inputs; both must score `≥ 9` to pass.
   - **Overnight Guardrails:** Safe git/non-git workspace checkpointing & rollback, 10-round cap, `with_budget` safety limits, 1 automatic read-only Architect re-plan on a 2-round stall, and immediate pause on external blockers.
4. **Phase 4 — Handoff**
   - Reports the verdict, round-by-round scorecard (including Confirmation Audit), visual progression carousel on UI/visual tasks, and clickable links to all deliverables.

## Prerequisites

- **Google Antigravity** with `run_workflow` support
- **Python 3.8+** installed on the local machine (required by `run_workflow`)

## Installation

### Option A: Install as a Plugin (Recommended for Teams & Git Updates)
Once granted access to this private repository:
```bash
agy plugin install https://github.com/xnickleonardx-droid/grill-to-goal
```
Or install manually from the folder/zip by placing the plugin folder at:
- **Windows:** `%USERPROFILE%\.gemini\config\plugins\grill-to-goal\`
- **macOS / Linux:** `~/.gemini/config/plugins/grill-to-goal/`
- **Team Workspace Repo:** `.agents/plugins/grill-to-goal/`

### Option B: Install as a Standalone Skill
Copy `skills/grill-to-goal/` (or unzip `grill-to-goal-skill.zip`) into:
- **Windows:** `%USERPROFILE%\.gemini\config\skills\grill-to-goal\`
- **macOS / Linux:** `~/.gemini/config/skills/grill-to-goal/`
- **Team Workspace Repo:** `.agents/skills/grill-to-goal/`

Antigravity auto-discovers skills on the next turn (no restart needed).

## Usage

This skill is **explicit opt-in only** (it will not hijack routine prompts). Trigger it with:
- `"Use grill-to-goal to build ..."`
- `"/grill-to-goal — help me design and build ..."`
- `"Define the goal first then loop until 9+ for ..."`
