# Phase 1 & Phase 2 Reference Templates

Use these templates during **Phase 1 (Discover, Interview & Gate 1)** and **Phase 2 (Read-Only Architect & Gate 2)**.

---

## 1. Silent Codebase Scanner Prompt (Phase 1, Step 1)

Invoke with `invoke_subagent`:
- `TypeName`: `"research"`
- `Model`: `"flash"`
- `Role`: `"Codebase Scanner"`

```markdown
Inspect the workspace at `<workspace_dir>` to gather facts relevant to the user's goal so we do not ask questions the codebase already answers.

User's initial goal statement:
<verbatim user prompt>

Return a concise structured brief covering:
1. Project stack, language/framework versions, package manager, and directory layout.
2. Existing files, modules, and patterns directly relevant to the goal.
3. Available build, test, typecheck, lint, and local dev server commands (verified from package.json, pyproject.toml, Makefile, etc.).
4. Existing constraints, conventions, or integration boundaries we must respect.
5. Genuine ambiguities that CANNOT be answered from the repo and should be asked in the interview.
```

---

## 2. `/grill-me` Design Tree Checklist (Phase 1, Step 2)

Walk down unresolved branches **one question at a time** using `ask_question` (recommended option first, prefixed with `(Recommended)`). Skip any branch already answered by the prompt or Codebase Scanner:

1. **Outcome & Scope:** Exact goal, target audience/users, and explicit **non-goals** (what to leave out).
2. **Deliverable Format & Location:** Workspace code changes vs standalone document/artifact; new files vs editing existing modules; backwards-compatibility expectations.
3. **Architecture & Key Trade-Offs:** Technology choices, UX/API shape, data persistence, error behavior, security/auth boundaries.
4. **Edge Cases & Failure Modes:** Empty/invalid states, scale/performance limits, external service failures, concurrency/idempotency.
5. **Objective Verification & Visual Surface:** What proves it works (unit/integration/e2e tests, typecheck, build, CLI smoke test, browser check)? Is there a visual UI that warrants per-round screenshots?
6. **Hard Constraints & Quality Bar:** Deadlines/budgets, forbidden dependencies, style constraints, or target score override (default `≥ 9/10`).

---

## 3. Gate 1 File Templates

### A. `<scratch_dir>/goal_contract.md` (Neutral — Read Directly by Blind Critics)

Keep this file 100% neutral and evergreen. Never mention rounds, retries, workflow mechanics, or model names inside it.

```markdown
# Goal Contract

## Objective
<Clear 2–4 sentence statement of the complete goal and why it matters.>

## Target Deliverable(s)
- **Mode:** `<workspace | candidate_file>`
- **Target Location:** `<workspace root / specific module paths OR standalone deliverable path>`
- **Deliverable Scope:** <Exact files, features, endpoints, UI views, or document sections required>

## Hard Constraints (Non-Negotiable)
- <Constraint 1>
- <Constraint 2>

## Explicit Non-Goals (Out of Scope)
- <Non-goal 1>
- <Non-goal 2>

## Key Decisions Locked During Interview
- **<Topic 1>:** <Resolved decision>
- **<Topic 2>:** <Resolved decision>

## Verification Requirements
- <Exact automated tests, builds, linters, runtime checks, or factual checks required to prove completion>
- **Visual Surface:** `<Yes — capture per-round browser/render screenshots for user review | No>`
```

### B. `<scratch_dir>/rubric.md` (Frozen Rubric — Read Directly by Blind Critics)

Pre-Lock Checklist before saving:
- **Count:** Default **5 parameters** (4–6 only if strongly justified).
- **Orthogonality:** Each parameter tests a distinct failure axis; fixing one does not automatically fix another.
- **No Fluffy Labels:** Never use *Overall Quality*, *Polish*, *Goodness*, or *Creativity*.
- **Falsifiable 9/10 Anchors:** Every `9/10` anchor specifies observable, verifiable criteria an adversarial critic can disprove if missing.
- **Complete Coverage:** Every hard constraint and key decision in `goal_contract.md` maps to at least one parameter.

```markdown
# Frozen Evaluation Rubric

**Goal:** <1-sentence neutral restatement of the objective>
**Pass Condition:** All parameters ≥ <target_score>/10 simultaneously (integers 1–10 only)

## 1. <Exact Orthogonal Parameter Name>
- **5:** <Surface attempt; major flaws, missing requirements, or broken logic>
- **7:** <Happy path works; noticeable edge cases, gaps, or unverified assumptions remain>
- **9:** <Concrete, falsifiable adversarial bar — virtually zero weaknesses and verified by evidence>
- **10:** <Textbook; genuinely no meaningful improvement left to make>

## 2. <Exact Orthogonal Parameter Name>
- **5:** ...
- **7:** ...
- **9:** ...
- **10:** ...

(Repeat through Parameter 5)
```

### C. UserFacing Gate 1 Artifact (`<artifact_dir>/goal_contract.md`)

Combine the contents of `goal_contract.md` and `rubric.md` into `<artifact_dir>/goal_contract.md` with `ArtifactMetadata: { UserFacing: true, RequestFeedback: true, Summary: "Gate 1: Goal Contract and Frozen Evaluation Rubric for user approval before planning." }`.

---

## 4. Read-Only Architect Prompt & Gate 2 Templates (Phase 2)

### A. Architect Subagent Prompt

Invoke with `invoke_subagent`:
- `TypeName`: `"research"` *(read-only sandbox — guarantees no premature file edits)*
- `Model`: `"inherit"`
- `Role`: `"Execution Architect"`

```markdown
You are the Execution Architect. Inspect the approved Goal Contract, Frozen Rubric, and workspace (if any) to design the optimal autonomous execution plan. Do NOT modify any files.

## Inputs
- Goal Contract: `<scratch_dir>/goal_contract.md`
- Frozen Rubric: `<scratch_dir>/rubric.md`
- Workspace Root: `<workspace_dir or "NONE (standalone candidate_file deliverable)">`

## Your Decisions
1. Choose `execution_mode`:
   - `"single"`: Tightly coupled codebase changes, small/medium scope, or standalone prose/design document (`candidate_file`).
   - `"parallel"`: Large or multi-module goals with 2–4 genuinely independent tracks that can be assigned **strictly disjoint `owned_paths`** (no shared file or overlapping parent/child directory between tracks!), followed by explicit `integration_steps` to wire shared entrypoints/configs together.
2. Specify concrete, deterministic `verification_commands` (real test/build/typecheck/lint/smoke commands that prove the 9/10 anchors in `verification.txt`).
3. Confirm `is_visual` (true only if the deliverable produces a visual UI/HTML/SVG/chart/image for per-round screenshots) and `pure_image_deliverable` (true ONLY if the deliverable itself is purely a generated image with no source code).
4. Recommend guardrails and model overrides only if the task warrants deviating from defaults (`target_score=9`, `max_rounds=10`, `stall_limit=2`, `max_replans=1`, `max_seconds=5400`, `max_agents=45`, `models={architect:"inherit", builder:"inherit", verifier:"flash", critic:"inherit", confirmation_critic:"inherit"}`).

Return BOTH:
1. A crisp Markdown Execution Plan suitable for Gate 2 user approval (`execution_plan.md`).
2. A single fenced ```json block strictly matching the `plan.json` schema below.
```

### B. Strict `plan.json` Schema (Saved to `<scratch_dir>/plan.json`)

```json
{
  "title": "Short descriptive goal title",
  "deliverable_mode": "workspace",
  "candidate_path": "",
  "execution_mode": "single",
  "is_visual": false,
  "pure_image_deliverable": false,
  "rubric_params": [
    "Exact Parameter 1 Name from rubric.md",
    "Exact Parameter 2 Name from rubric.md",
    "Exact Parameter 3 Name from rubric.md",
    "Exact Parameter 4 Name from rubric.md",
    "Exact Parameter 5 Name from rubric.md"
  ],
  "workstreams": [
    {
      "id": "ws-1",
      "title": "Core Implementation",
      "goal": "Exact technical instructions, architecture, interfaces, and edge cases to implement.",
      "owned_paths": [
        "src/feature/"
      ],
      "acceptance_criteria": [
        "Concrete check 1",
        "Concrete check 2"
      ]
    }
  ],
  "integration_steps": "When execution_mode is parallel, exact steps to wire workstreams together in shared entrypoints/configs. Empty string for single mode.",
  "verification_commands": [
    "npm test",
    "npm run typecheck",
    "npm run build"
  ],
  "visual_target_url_or_hint": "Optional dev server command / URL / file path when is_visual is true",
  "guardrails": {
    "target_score": 9,
    "max_rounds": 10,
    "stall_limit": 2,
    "max_replans": 1,
    "max_seconds": 5400,
    "max_agents": 45,
    "max_tokens": null
  },
  "models": {
    "architect": "inherit",
    "builder": "inherit",
    "verifier": "flash",
    "critic": "inherit",
    "confirmation_critic": "inherit"
  }
}
```

> **Path Disjointness Rule:** When `execution_mode == "parallel"`, no two workstreams may share an `owned_paths` entry or have one path be a parent directory of another. Put shared glue files (e.g., `src/index.ts`, `package.json`, root routes) inside `integration_steps` rather than inside a parallel workstream. Note: `scripts/goal_loop.py` enforces this check programmatically and falls back to sequential execution if an overlap is detected.
