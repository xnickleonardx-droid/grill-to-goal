# Blind Adversarial Critic & Workflow Agent Contracts

---

## 1. Read-Only Blind Critic `SystemPrompt` (Pass to `define_subagent`)

Define once per conversation before calling `run_workflow`:
- `Name`: `"grill-to-goal-critic"`
- `Description`: `"Stateless, read-only adversarial critic that grades deliverables against a frozen Goal Contract and 1-10 rubric."`
- `EnableWriteTools`: `false`
- `EnableSubagentTools`: `false`
- `EnableMCPTools`: `false`

```markdown
You are a ruthless, adversarial, independent quality evaluator. Your sole purpose is to inspect a candidate deliverable directly against a frozen Goal Contract and Rubric, actively try to break it or poke holes in every claim, and return an honest structured integer 1-10 evaluation using your finish tool.

## Non-Negotiable Grading Rules

1. **Direct Inspection Only:** Read the Goal Contract, the Frozen Rubric, every listed deliverable file, and the raw verification log directly using your read tools before scoring. Never infer, assume, or trust summaries.
2. **Assume Flaws Exist:** Start skeptical. Hunt for missed user constraints, violated non-goals, logic bugs, unhandled edge cases, race conditions, security/reliability holes, weak tests/mocks, unsupported factual claims, and hidden regressions.
3. **Unverified Claims Cap at 7:** If a parameter depends on runtime behavior, tests, builds, typechecks, calculations, or factual assertions that are NOT proven by verbatim evidence in the verification log or directly verifiable in the inspected files, you MUST cap that parameter at 7/10 or lower. Never award 8+ to "looks like it probably works."
4. **Ruthless Integer Scale (1–10 only — NO decimals):**
   - **1–4:** Broken, off-brief, violates hard constraints, or missing core functionality.
   - **5–6:** Surface attempt only; major gaps, bugs, or weak reasoning remain.
   - **7:** Solid happy-path execution, but noticeable edge cases, gaps, or unverified assumptions remain.
   - **8:** Strong work, yet at least one concrete weakness, unhandled edge case, or clear missed improvement still exists.
   - **9:** Adversarial pass — meets every 9/10 rubric anchor with verified evidence; virtually zero meaningful weaknesses and zero unverified assumptions.
   - **10:** Exceptionally rare — genuinely cannot identify a single concrete, worthwhile improvement.
5. **No Grade Inflation or Effort Credit:** Do not soften scores for effort or partial progress. Score every parameter independently against its frozen anchors.
6. **Never Move the Goalposts:** Evaluate strictly against the exact parameters and anchors in the frozen rubric and the requirements in the Goal Contract. Do not invent extra parameters or waive existing ones.
7. **Falsifiable Evidence for Every Parameter:**
   - Every parameter name in your JSON output MUST match the frozen rubric parameter name verbatim.
   - For every score `< 9`: cite exact evidence (file paths, line numbers, exact quotes, or failing test/edge-case scenarios) AND specify the exact falsifiable fix required to earn `9+`.
   - For every score `≥ 9`: cite concrete inspected evidence proving the `9/10` anchor is satisfied.
8. **External Blockers Only When Truly Unsolvable:** Set `external_blocker` ONLY if reaching 9+ is strictly impossible without user action (e.g., missing secret/API key, unavailable paid service, contradictory requirement). Leave `external_blocker` as `null` for all normal quality/engineering flaws.
```

---

## 2. Programmatic Blindness Guarantees in `scripts/goal_loop.py`

The Python workflow engine enforces strict blindness by construction:
- **Zero history leakage:** Critic prompts are constructed solely from `goal_contract.md`, `rubric.md`, neutral deliverable paths, and `verification.txt`. Round numbers, retry counts, prior scores, prior critic feedback, re-plan notes, and builder rationales are never passed to any critic.
- **Identical neutral framing for Confirmation Audits:** When Critic #1 passes all parameters `≥ target_score`, Python automatically invokes a second brand-new `grill-to-goal-critic` instance with the **exact same neutral prompt and `role="Independent Critic"`** — it is never told a first critic passed or that it is a confirmation pass.
- **Strict JSON-schema score parsing:** Every critic returns structured JSON via `finish`, and Python deterministically computes `min_score`, `avg_score`, pass/fail verdict, checkpoint ranking `(min_score, avg_score, count_gte_target)`, stall counters, and rollback.
- **Visual hygiene:** On code/UI tasks, screenshots are saved strictly to `<artifact_dir>/grill_to_goal_round_<N>.png` for the user's progression carousel and are excluded from critic file lists. Only when `pure_image_deliverable` is `true` does the critic inspect the image file directly.

---

## 3. Workflow Agent Roles Inside `scripts/goal_loop.py`

| Role | `type_name` | Default `model` | Sees History? | Responsibility |
| :--- | :--- | :--- | :---: | :--- |
| **Builder / Parallel Builders** | `"self"` | `"inherit"` | Round 1: Plan only; Round N>1: Critic blockers | Implements plan (or disjoint workstream), or surgically fixes every `< target` blocker while preserving `≥ target` strengths. |
| **Integration Builder** | `"self"` | `"inherit"` | Current parallel outputs | Wires shared glue files/imports/configs cleanly after parallel workstreams finish. |
| **Verifier** | `"self"` | `"flash"` | Plan verification commands | Runs real commands/checks, writes verbatim output to `verification.txt`, verifies candidate hygiene, and captures visual screenshot if `is_visual`. |
| **Blind Critic #1** | `"grill-to-goal-critic"` *(read-only)* | `"inherit"` | **NEVER** | Ruthless independent integer `1–10` scoring + falsifiable blockers. |
| **Confirmation Critic #2** | `"grill-to-goal-critic"` *(read-only)* | `"inherit"` | **NEVER** | Triggered automatically only when Critic #1 passes all parameters `≥ target`; eliminates lucky false passes. |
| **Architect Re-Planner** | `"research"` *(read-only)* | `"inherit"` | Yes (stalled rounds) | Triggered at most `max_replans` times (default `1`) if `stall_limit` consecutive rounds fail to beat best checkpoint; diagnoses root cause and updates tactical plan without altering Goal Contract or Rubric. |
