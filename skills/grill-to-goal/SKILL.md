---
name: grill-to-goal
description: >-
  Combine an upfront /grill-me design interview with an autonomous multi-agent
  /goal build-verify-critique loop. Interviews the user one question at a time to
  lock a Goal Contract and frozen rubric (Gate 1), plans adaptive single or
  parallel execution via a read-only Architect (Gate 2), then runs a bundled
  deterministic Python run_workflow engine that builds, objectively verifies, and
  loops with a fresh read-only blind adversarial critic plus an automatic second
  independent Confirmation Critic until all rubric parameters simultaneously score
  9/10 or higher. Activate ONLY when explicitly requested by the user (e.g.,
  "/grill-to-goal", "use grill-to-goal", "grill me then run as a goal",
  "define the goal first then loop until 9+").
---

# Grill-to-Goal (Define, Plan, Autonomously Build to Dual-Critic 9+)

Turn an open-ended or high-stakes request into an airtight **Goal Contract + Frozen Rubric** through a structured `/grill-me` interview, verify the **Execution Plan** with a read-only Architect, and then execute completely hands-off through a deterministic `run_workflow` Python loop until **two independent blind adversarial critics** agree every locked parameter meets **9/10 or higher**.

---

## Core Invariants

1. **Two Explicit Sign-Off Gates Before Building:** Never edit deliverables or launch autonomous execution until the user approves:
   - **Gate 1:** `goal_contract.md` + Frozen ~5-Parameter Rubric (`rubric.md`)
   - **Gate 2:** Read-only Architect's `execution_plan.md` + structured `plan.json`
2. **Codebase First, One Question at a Time:** When working in a workspace, run a fast read-only `research` subagent (`Model: "flash"`) first so you never ask questions the repository already answers. Walk down every branch of the design tree asking **one question at a time** via `ask_question` with your `(Recommended)` option first.
3. **Deterministic Autonomous Engine (`run_workflow`):** Phase 3 always executes via the bundled [goal_loop.py](./scripts/goal_loop.py) script so Python — not LLM memory — enforces round limits, strict JSON-schema score parsing, workspace checkpoint/rollback, blindness hygiene, parallel fan-out, and `with_budget` caps.
4. **Adaptive Architect-Driven Splitting:** In Gate 2, the Architect decides between a **single Builder** (tightly coupled work) or **parallel specialist Builders** with strictly disjoint `owned_paths` plus an Integration pass, followed by a unified Verification pass.
5. **Blind Dual-Critic 9+ Verification:** Never self-grade. Every round spawns a brand-new, read-only `grill-to-goal-critic` agent seeing ONLY the neutral Goal Contract, frozen Rubric, deliverable file paths, and raw `verification.txt` — never round numbers, prior scores, history, or author rationales. Unverified claims cap at **≤ 7/10**. The first time Critic #1 scores every parameter **≥ target** (default `9`), Python automatically launches a **second independent blind Critic** with identical neutral inputs; the goal passes ONLY when **both** score **≥ target** across every parameter.
6. **Smart Overnight Guardrails & Model Tiering:**
   - Defaults (all overridable in Gate 2): `target_score: 9`, `max_rounds: 10`, `stall_limit: 2`, `max_replans: 1` (1 automatic read-only Architect re-plan from best checkpoint after 2 stalled rounds before pausing and restoring best checkpoint), `max_seconds: 5400` (90 min), `max_agents: 45`.
   - External blockers (missing credentials, unreachable services, ambiguous business decisions) pause immediately with a clear Blocker Report instead of burning budget.
   - Default model tiering: `"inherit"` for Architects, Builders, and Critics; `"flash"` for codebase discovery and mechanical test-runner Verification.
7. **Visual Progression (UI / Visual Tasks Only):** When `is_visual` is true, the Verifier captures a per-round screenshot at `<artifact_dir>/grill_to_goal_round_<N>.png` for a `Round 1 → Final` progression carousel. Code critics do **not** receive screenshots (only pure-image deliverables pass the image to critics).

---

## Directory Layout for Runtime Files

- **Scratch dir** (`<scratch_dir>`): `<appDataDir>/brain/<conversation-id>/scratch/grill-to-goal` — holds `goal_contract.md`, `rubric.md`, `execution_plan.md`, `plan.json`, `verification.txt`, `candidate.md` (prose tasks), `baseline_snapshot/`, `best_checkpoint/`, and `run_summary.json`. Never pollute the user's repository with temporary loop files.
- **Artifact dir** (`<artifact_dir>`): `<appDataDir>/brain/<conversation-id>` — holds UserFacing Gate 1 & Gate 2 approval artifacts, round screenshots (`grill_to_goal_round_<N>.png`), and the visual progression carousel (`grill_to_goal_progression.md`).

---

## Workflow

Use `update_steps` once you start Phase 1 to track the four phases live.

### Phase 1: Codebase Discovery, `/grill-me` Interview & Gate 1

Read [grill-and-contract.md](./references/grill-and-contract.md) before drafting the Gate 1 artifacts.

1. **Silent Context Scan (When Workspace Exists):** If an active workspace or target project directory exists, invoke a read-only `research` subagent (`Model: "flash"`, `Role: "Codebase Scanner"`) to map relevant architecture, stack, existing tests/commands, and conventions. Skip if there is no codebase.
2. **One-at-a-Time `/grill-me` Interview:** Walk down each unresolved branch of the design tree (objective, scope, non-goals, hard constraints, deliverable format/paths, verification criteria, edge cases, risk tolerance) using `ask_question`:
   - Ask **one question at a time**.
   - Never ask something you can verify from the codebase.
   - Always put your recommended choice first prefixed with `(Recommended)`.
   - Stop interviewing as soon as shared understanding is complete — do not invent unnecessary questions.
3. **Write Gate 1 Artifacts (Goal Contract + Frozen Rubric):**
   - Design **5 orthogonal, falsifiable parameters** (4–6 only if strongly justified) with concrete `5 / 7 / 9 / 10` anchors covering every explicit user requirement. Never use vague labels (`Quality`, `Polish`, `Overall`).
   - Write `<scratch_dir>/goal_contract.md` (strictly neutral — no round/meta notes, since blind critics read it directly).
   - Write `<scratch_dir>/rubric.md` (exact frozen rubric structure from [grill-and-contract.md](./references/grill-and-contract.md)).
   - Write UserFacing artifact `<artifact_dir>/goal_contract.md` combining the Goal Contract + Frozen Rubric with `ArtifactMetadata: { UserFacing: true, RequestFeedback: true, Summary: "..." }`.
4. **GATE 1 PAUSE:** Point the user to the artifact, briefly note they can approve as-is or adjust any constraint, rubric parameter, or target score (default `9/10`), and **stop** until they approve. If they request edits, update both `<scratch_dir>` and `<artifact_dir>` files and re-confirm.

---

### Phase 2: Read-Only Architect Planning & Gate 2

1. **Invoke Read-Only Architect:** Launch a fresh `research` subagent (`Model: "inherit"`, `Role: "Execution Architect"`) using the Architect prompt in [grill-and-contract.md](./references/grill-and-contract.md). Pass the exact contents/paths of `goal_contract.md` and `rubric.md` plus workspace root.
   - Because `research` is read-only, the Architect cannot prematurely edit deliverables.
   - The Architect decides `execution_mode` (`"single"` vs `"parallel"` with strictly disjoint `owned_paths`), `workstreams`, `integration_steps`, `verification_commands`, `is_visual`, `deliverable_mode`, and recommended `guardrails` / `models`.
2. **Persist Gate 2 Plan Artifacts:**
   - Write the Architect's validated structured JSON to `<scratch_dir>/plan.json` (conforming strictly to the schema in [grill-and-contract.md](./references/grill-and-contract.md)).
   - Write `<scratch_dir>/execution_plan.md` and UserFacing artifact `<artifact_dir>/execution_plan.md` (`UserFacing: true, RequestFeedback: true`) summarizing:
     - Execution topology (`single` vs `parallel` workstreams & file ownership)
     - Concrete verification commands & visual screenshot flag
     - Guardrails (`target_score`, `max_rounds`, `stall_limit`, `max_replans`, `max_seconds`, `max_agents`) & model tiering (`inherit` vs `flash`)
3. **GATE 2 PAUSE:** Point the user to the plan artifact and invite them to reply `"Go"` (or `"/goal Go"` if they also want Antigravity's harness-level overnight continuation audit after the workflow completes) — or request adjustments to splitting, models, or caps. Do **not** launch Phase 3 until approved.

---

### Phase 3: Register Read-Only Critic & Run Autonomous Workflow

Read [critic-and-prompts.md](./references/critic-and-prompts.md) before defining the critic.

1. **Define Read-Only Blind Critic (Once per Conversation):**
   Call `define_subagent`:
   - `Name`: `"grill-to-goal-critic"`
   - `Description`: `"Stateless, read-only adversarial critic that grades deliverables against a frozen Goal Contract and 1-10 rubric."`
   - `EnableWriteTools`: `false`
   - `EnableSubagentTools`: `false`
   - `EnableMCPTools`: `false`
   - `SystemPrompt`: Exact adversarial prompt from [critic-and-prompts.md](./references/critic-and-prompts.md).
2. **Launch Bundled `run_workflow` Engine:**
   Call `run_workflow` with:
   - `ScriptPath`: Absolute path to [goal_loop.py](./scripts/goal_loop.py) resolved from this skill's own directory (the parent folder of this `SKILL.md`)
   - `Description`: Concise goal summary (e.g., `"Grill-to-Goal autonomous loop: <short task title>"`)
   - `Cwd`: Active workspace root (or `<scratch_dir>` for non-workspace tasks)
   - `Args`:
     ```json
     {
       "scratch_dir": "<absolute path to scratch_dir>",
       "artifact_dir": "<absolute path to artifact_dir>",
       "workspace_dir": "<absolute path to workspace root, or empty string for candidate_file mode>",
       "contract_path": "<scratch_dir>/goal_contract.md",
       "rubric_path": "<scratch_dir>/rubric.md",
       "plan_path": "<scratch_dir>/plan.json",
       "plan_md_path": "<scratch_dir>/execution_plan.md",
       "critic_type_name": "grill-to-goal-critic"
     }
     ```
   - Leave `WaitMsBeforeAsync` unset (`0`) so the workflow runs cleanly in the background; stop calling tools and let the system notify you automatically when it finishes.

---

### Phase 4: Final Verdict, Scorecard & Deliverable Handoff

When `run_workflow` completes, read `<scratch_dir>/run_summary.json` (plus any final deliverable paths) and present:

1. **Upfront Verdict:**
   - **PASSED (Dual-Critic Verified):** `All parameters ≥ <target>/10 confirmed independently by two blind critics in Round N (Critic 1 Min/Avg, Critic 2 Min/Avg).`
   - **PAUSED (`STALLED` / `ROUND_CAP` / `BUDGET_EXCEEDED`):** State exact stop reason, which best checkpoint (`Round K`) was restored, exact remaining critic blockers, and ask whether the user wants to run more rounds, relax/refine a constraint, or accept the best checkpoint.
   - **BLOCKED (`EXTERNAL_BLOCKER`):** State the exact blocker (e.g., missing credentials/API key/decision), confirm best checkpoint state, and tell the user what input unblocks resuming.
2. **Compact Locked Rubric Summary + Round-by-Round Scorecard Table:**
   Include 1 line per frozen parameter (`9/10` bar) followed by the progression table across every round (including any `Re-Plan` events and the `Confirmation Audit` scores), plus total workflow tokens & elapsed time.
3. **Visual Progression Carousel (When Screenshots Exist):**
   Write a UserFacing artifact at `<artifact_dir>/grill_to_goal_progression.md` with the scorecard and a ````carousel` stepping through `grill_to_goal_round_1.png` → final round. Link the artifact cleanly rather than duplicating it in chat.
4. **Deliverable Links & Verification Summary:**
   - Workspace tasks: link all created/modified files with clickable `file://` links and summarize objective check results from `verification.txt`.
   - Prose/strategy/design tasks (`candidate_file`): present or link `<scratch_dir>/candidate.md` (or write to the user's requested output path if specified in the Goal Contract).
5. **`/goal` Completion Discipline:**
   If the user invoked `/goal` on this task, emit `<!-- GOAL_COMPLETE -->` **ONLY** when `status == "PASSED"` (dual-critic verified). If `PAUSED` or `BLOCKED`, do **not** emit `<!-- GOAL_COMPLETE -->` — report the exact state and ask the user how they want to proceed (or emit `<!-- GOAL_CANCELLED -->` if they tell you to stop).

---

## Escape Hatches & Overrides

- **Explicit Opt-In Only:** Never trigger `grill-to-goal` on routine prompts.
- **Invoked Without a Task:** Briefly explain the 4-phase flow (Interview + Gate 1 Contract/Rubric → Read-Only Architect + Gate 2 Plan → Autonomous `run_workflow` loop → Dual-Critic 9+ Verification) and ask what goal they want to build.
- **User Overrides:** Honor any explicit override at Gate 1 or Gate 2 (target score, max rounds, max replans, budgets, single vs parallel, model tiers, or skipping visual screenshots).
- **Resuming After a Pause or Blocker:** Because `<scratch_dir>/goal_contract.md`, `rubric.md`, `plan.json`, and `run_summary.json` persist on disk, once the user resolves a blocker or adjusts constraints, update `plan.json` (or pass `"resume_from_summary": true` in `Args`) and re-run `scripts/goal_loop.py` without re-running the entire interview.
