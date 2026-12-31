"""
Grill-to-Goal Autonomous Execution Engine (run_workflow script).

Deterministically orchestrates:
  1. Adaptive Build (single Builder OR parallel disjoint-path Builders + Integration)
  2. Objective Verification (+ per-round screenshot capture when is_visual=True)
  3. Fresh Read-Only Blind Adversarial Critic (strict JSON-schema 1-10 integer scoring)
  4. Automatic 2nd Independent Blind Confirmation Critic whenever Critic #1 hits >= target
  5. Safe Checkpoint & Rollback (works on git and non-git workspaces + candidate_file mode)
  6. Automatic Read-Only Architect Re-Plan on stall (up to max_replans) + with_budget guardrails

Designed to run via Antigravity's `run_workflow` tool.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

# ---------------------------------------------------------------------------
# Constants & JSON Schemas
# ---------------------------------------------------------------------------

VALID_MODELS = {"inherit", "flash_lite", "flash", "pro"}

IGNORED_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".next",
    ".nuxt",
    "dist",
    "build",
    "target",
    ".turbo",
    ".cache",
    ".pytest_cache",
    ".mypy_cache",
    ".parcel-cache",
    ".svelte-kit",
    "coverage",
}

MAX_HASH_BYTES = 25 * 1024 * 1024
MAX_SINGLE_BACKUP_BYTES = 5 * 1024 * 1024
MAX_BASELINE_BACKUP_TOTAL = 50 * 1024 * 1024

FALLBACK_CRITIC_RULES = """\
You are a ruthless, adversarial, independent quality evaluator.
Read the Goal Contract, Frozen Rubric, deliverable files, and verification log directly before scoring.
- Integer scores 1-10 ONLY (no decimals).
- Unverified runtime/test/factual claims MUST be capped at <= 7/10.
- 9/10 requires virtually zero weaknesses and verified evidence for every 9/10 anchor; 10/10 is exceptionally rare.
- Every parameter name in `scores` MUST match the frozen rubric parameter names verbatim.
- For any score < 9, cite exact evidence (file/line/quote/failing case) and the exact falsifiable fix needed.
- Set `external_blocker` ONLY if reaching 9+ is impossible without user action (e.g. missing credentials/API key); otherwise null.
"""

BUILDER_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "files_touched": {"type": "array", "items": {"type": "string"}},
        "external_blocker": {"type": ["string", "null"]},
    },
    "required": ["summary", "files_touched", "external_blocker"],
}

VERIFIER_SCHEMA = {
    "type": "object",
    "properties": {
        "checks_passed": {"type": "boolean"},
        "summary": {"type": "string"},
        "deliverable_files": {"type": "array", "items": {"type": "string"}},
        "screenshot_path": {"type": ["string", "null"]},
        "external_blocker": {"type": ["string", "null"]},
    },
    "required": [
        "checks_passed",
        "summary",
        "deliverable_files",
        "screenshot_path",
        "external_blocker",
    ],
}

CRITIC_SCHEMA = {
    "type": "object",
    "properties": {
        "scores": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "parameter": {"type": "string"},
                    "score": {"type": "integer", "minimum": 1, "maximum": 10},
                    "evidence_checked": {"type": "string"},
                    "weaknesses": {"type": "string"},
                    "required_fix": {"type": "string"},
                },
                "required": [
                    "parameter",
                    "score",
                    "evidence_checked",
                    "weaknesses",
                    "required_fix",
                ],
            },
        },
        "external_blocker": {"type": ["string", "null"]},
    },
    "required": ["scores", "external_blocker"],
}

REPLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "external_blocker": {"type": ["string", "null"]},
        "diagnosis": {"type": "string"},
        "execution_mode": {"type": "string", "enum": ["single", "parallel"]},
        "workstreams": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "title": {"type": "string"},
                    "goal": {"type": "string"},
                    "owned_paths": {"type": "array", "items": {"type": "string"}},
                    "acceptance_criteria": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["id", "title", "goal", "owned_paths", "acceptance_criteria"],
            },
        },
        "integration_steps": {"type": "string"},
        "verification_commands": {"type": "array", "items": {"type": "string"}},
        "tactical_instructions": {"type": "string"},
    },
    "required": [
        "external_blocker",
        "diagnosis",
        "execution_mode",
        "workstreams",
        "integration_steps",
        "verification_commands",
        "tactical_instructions",
    ],
}


# ---------------------------------------------------------------------------
# Pure Utility Helpers
# ---------------------------------------------------------------------------


def norm_model(value, default="inherit"):
    if isinstance(value, str) and value in VALID_MODELS:
        return value
    return default


def clean_blocker(value):
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"none", "null", "n/a", "no", "false"}:
        return None
    return text


def parse_rubric_params_from_md(rubric_path: Path):
    if not rubric_path.exists():
        return []
    text = rubric_path.read_text(encoding="utf-8", errors="replace")
    params = []
    for line in text.splitlines():
        m = re.match(r"^\s*##\s+(?:\d+[\.\)]\s*)?(.+?)\s*$", line)
        if m:
            name = m.group(1).strip()
            if name and not name.lower().startswith(("frozen ", "goal", "pass condition")):
                params.append(name)
    return params


def norm_param_key(name: str):
    s = str(name).strip().lower()
    s = re.sub(r"^\d+[\.\)\-:\s]+", "", s)
    s = re.sub(r"\s+", " ", s)
    return s


def normalize_rel_path(raw: str):
    p = str(raw).strip().replace("\\", "/")
    p = re.sub(r"^\./+", "", p)
    p = p.strip("/")
    if os.name == "nt":
        p = p.lower()
    return p


def paths_are_disjoint(workstreams):
    if not isinstance(workstreams, list) or len(workstreams) < 2:
        return False
    seen = []
    for idx, ws in enumerate(workstreams):
        owned = ws.get("owned_paths") or []
        if not owned:
            return False
        normed = [normalize_rel_path(p) for p in owned if str(p).strip()]
        if not normed:
            return False
        for p in normed:
            for prev_idx, prev_p in seen:
                if prev_idx == idx:
                    continue
                if p == prev_p or p.startswith(prev_p + "/") or prev_p.startswith(p + "/"):
                    return False
            seen.append((idx, p))
    return True


def is_subpath(child: Path, parent: Path):
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except Exception:
        return False


def sha256_file(path: Path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def evaluate_critic_payload(raw_payload, expected_params, target_score):
    """Map raw JSON critic scores onto frozen rubric_params deterministically."""
    raw_items = raw_payload.get("scores") or []
    by_key = {}
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        k = norm_param_key(item.get("parameter", ""))
        if k and k not in by_key:
            by_key[k] = item

    scores_map = {}
    details = []
    missing = []

    for param in expected_params:
        k = norm_param_key(param)
        matched = by_key.get(k)
        if matched is None:
            # Soft substring fallback only if unique
            candidates = [v for rk, v in by_key.items() if k in rk or rk in k]
            if len(candidates) == 1:
                matched = candidates[0]

        if matched is None:
            missing.append(param)
            scores_map[param] = 1
            details.append(
                {
                    "parameter": param,
                    "score": 1,
                    "evidence_checked": "Missing from evaluator output",
                    "weaknesses": "Evaluator omitted this frozen rubric parameter.",
                    "required_fix": "Verify deliverable satisfies this rubric parameter and re-evaluate.",
                }
            )
            continue

        try:
            val = int(round(float(matched.get("score", 1))))
        except Exception:
            val = 1
        val = max(1, min(10, val))
        scores_map[param] = val
        details.append(
            {
                "parameter": param,
                "score": val,
                "evidence_checked": str(matched.get("evidence_checked", "")).strip(),
                "weaknesses": str(matched.get("weaknesses", "")).strip(),
                "required_fix": str(matched.get("required_fix", "")).strip(),
            }
        )

    vals = [scores_map[p] for p in expected_params]
    min_score = min(vals) if vals else 0
    avg_score = round(sum(vals) / len(vals), 1) if vals else 0.0
    count_pass = sum(1 for v in vals if v >= target_score)
    passed = bool(vals) and all(v >= target_score for v in vals)
    rank = (min_score, avg_score, count_pass)
    blockers = [d for d in details if d["score"] < target_score]

    return {
        "scores": scores_map,
        "details": details,
        "missing_params": missing,
        "min_score": min_score,
        "avg_score": avg_score,
        "count_pass": count_pass,
        "passed": passed,
        "rank": rank,
        "blockers": blockers,
        "external_blocker": clean_blocker(raw_payload.get("external_blocker")),
    }


def merge_dual_critic(c1, c2, expected_params, target_score):
    """Conservatively combine Critic #1 and Confirmation Critic #2 using per-parameter min."""
    scores_map = {}
    blockers = []
    c1_by_p = {d["parameter"]: d for d in c1["details"]}
    c2_by_p = {d["parameter"]: d for d in c2["details"]}

    for p in expected_params:
        s1 = c1["scores"][p]
        s2 = c2["scores"][p]
        s_min = min(s1, s2)
        scores_map[p] = s_min
        if s_min < target_score:
            # Prefer whichever critic caught the flaw (usually Critic #2)
            src = c2_by_p[p] if s2 <= s1 else c1_by_p[p]
            blockers.append(
                {
                    "parameter": p,
                    "score": s_min,
                    "evidence_checked": src["evidence_checked"],
                    "weaknesses": src["weaknesses"],
                    "required_fix": src["required_fix"],
                }
            )

    vals = [scores_map[p] for p in expected_params]
    min_score = min(vals) if vals else 0
    avg_score = round(sum(vals) / len(vals), 1) if vals else 0.0
    count_pass = sum(1 for v in vals if v >= target_score)
    passed = bool(vals) and all(v >= target_score for v in vals)
    return {
        "scores": scores_map,
        "min_score": min_score,
        "avg_score": avg_score,
        "count_pass": count_pass,
        "passed": passed,
        "rank": (min_score, avg_score, count_pass),
        "blockers": blockers,
    }


# ---------------------------------------------------------------------------
# Safe Deterministic Checkpoint Manager (Workspace + Candidate File)
# ---------------------------------------------------------------------------


class CheckpointManager:
    def __init__(self, deliverable_mode, scratch_dir: Path, artifact_dir: Path, workspace_dir, candidate_path: Path):
        self.mode = deliverable_mode
        self.scratch_dir = scratch_dir.resolve()
        self.artifact_dir = artifact_dir.resolve()
        self.workspace_dir = Path(workspace_dir).resolve() if workspace_dir else None
        self.candidate_path = candidate_path.resolve()

        self.baseline_dir = self.scratch_dir / "baseline_snapshot"
        self.best_dir = self.scratch_dir / "best_checkpoint"
        self.best_files_dir = self.best_dir / "files"
        self.manifest_path = self.best_dir / "manifest.json"

        self.baseline_hashes = {}
        self.backed_up_baseline = set()
        self.is_git_repo = False
        self.git_dirty_at_baseline = set()
        self.has_best = False

    def _detect_git(self):
        if not self.workspace_dir or not self.workspace_dir.exists():
            return
        try:
            r = subprocess.run(
                ["git", "rev-parse", "--is-inside-work-tree"],
                cwd=str(self.workspace_dir),
                capture_output=True,
                text=True,
                timeout=10,
            )
            if r.returncode == 0 and r.stdout.strip().lower() == "true":
                self.is_git_repo = True
                st = subprocess.run(
                    ["git", "status", "--porcelain", "-uall"],
                    cwd=str(self.workspace_dir),
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                if st.returncode == 0:
                    for line in st.stdout.splitlines():
                        if len(line) > 3:
                            path_part = line[3:].strip().strip('"')
                            if " -> " in path_part:
                                path_part = path_part.split(" -> ")[-1].strip().strip('"')
                            self.git_dirty_at_baseline.add(path_part.replace("\\", "/"))
        except Exception:
            self.is_git_repo = False

    def scan_workspace(self):
        if not self.workspace_dir or not self.workspace_dir.exists():
            return {}
        hashes = {}
        for root_str, dirs, files in os.walk(self.workspace_dir):
            root = Path(root_str)
            # Prune ignored dirs and scratch/artifact dirs if nested inside workspace
            kept = []
            for d in dirs:
                if d in IGNORED_DIRS:
                    continue
                dp = root / d
                if is_subpath(dp, self.scratch_dir) or is_subpath(dp, self.artifact_dir):
                    continue
                kept.append(d)
            dirs[:] = kept

            for fname in files:
                fp = root / fname
                try:
                    if fp.is_symlink() or not fp.is_file():
                        continue
                    size = fp.stat().st_size
                    if size > MAX_HASH_BYTES:
                        continue
                    rel = fp.relative_to(self.workspace_dir).as_posix()
                    hashes[rel] = sha256_file(fp)
                except Exception:
                    continue
        return hashes

    def capture_baseline(self):
        if self.mode == "candidate_file":
            self.baseline_dir.mkdir(parents=True, exist_ok=True)
            if self.candidate_path.exists():
                shutil.copy2(self.candidate_path, self.baseline_dir / "candidate.md")
            return

        if not self.workspace_dir or not self.workspace_dir.exists():
            return

        self._detect_git()
        self.baseline_hashes = self.scan_workspace()
        if self.baseline_dir.exists():
            shutil.rmtree(self.baseline_dir, ignore_errors=True)
        self.baseline_dir.mkdir(parents=True, exist_ok=True)

        total_copied = 0
        for rel in sorted(self.baseline_hashes.keys()):
            src = self.workspace_dir / Path(rel)
            try:
                sz = src.stat().st_size
                if sz > MAX_SINGLE_BACKUP_BYTES:
                    continue
                if total_copied + sz > MAX_BASELINE_BACKUP_TOTAL:
                    continue
                dst = self.baseline_dir / Path(rel)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                self.backed_up_baseline.add(rel)
                total_copied += sz
            except Exception:
                continue

    def changed_files_since_baseline(self):
        if self.mode == "candidate_file":
            return [str(self.candidate_path)] if self.candidate_path.exists() else []
        now = self.scan_workspace()
        changed = [
            str((self.workspace_dir / Path(rel)).resolve())
            for rel, h in sorted(now.items())
            if self.baseline_hashes.get(rel) != h
        ]
        return changed

    def save_best(self, round_num: int):
        if self.best_dir.exists():
            shutil.rmtree(self.best_dir, ignore_errors=True)
        self.best_dir.mkdir(parents=True, exist_ok=True)

        if self.mode == "candidate_file":
            if self.candidate_path.exists():
                shutil.copy2(self.candidate_path, self.best_dir / "candidate.md")
                self.manifest_path.write_text(
                    json.dumps({"round": round_num, "mode": "candidate_file"}, indent=2),
                    encoding="utf-8",
                )
                self.has_best = True
            return

        if not self.workspace_dir or not self.workspace_dir.exists():
            return

        self.best_files_dir.mkdir(parents=True, exist_ok=True)
        now = self.scan_workspace()
        changed_or_added = [rel for rel, h in sorted(now.items()) if self.baseline_hashes.get(rel) != h]
        deleted = [rel for rel in sorted(self.baseline_hashes.keys()) if rel not in now]

        for rel in changed_or_added:
            src = self.workspace_dir / Path(rel)
            dst = self.best_files_dir / Path(rel)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

        manifest = {
            "round": round_num,
            "mode": "workspace",
            "changed_or_added": changed_or_added,
            "deleted": deleted,
        }
        self.manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        self.has_best = True

    def _restore_baseline_file(self, rel: str):
        backup = self.baseline_dir / Path(rel)
        target = self.workspace_dir / Path(rel)
        if backup.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(backup, target)
            return True
        if self.is_git_repo and rel not in self.git_dirty_at_baseline:
            try:
                r = subprocess.run(
                    ["git", "checkout", "--", rel],
                    cwd=str(self.workspace_dir),
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                return r.returncode == 0
            except Exception:
                return False
        return False

    def restore_best(self):
        if not self.has_best or not self.manifest_path.exists():
            return False

        if self.mode == "candidate_file":
            saved = self.best_dir / "candidate.md"
            if saved.exists():
                self.candidate_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(saved, self.candidate_path)
                return True
            return False

        if not self.workspace_dir or not self.workspace_dir.exists():
            return False

        manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        best_changed = set(manifest.get("changed_or_added", []))
        best_deleted = set(manifest.get("deleted", []))
        now = self.scan_workspace()

        # 1. Restore every file modified or added in the best round
        for rel in sorted(best_changed):
            src = self.best_files_dir / Path(rel)
            dst = self.workspace_dir / Path(rel)
            if src.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)

        # 2. Enforce files intentionally deleted in the best round
        for rel in sorted(best_deleted):
            dst = self.workspace_dir / Path(rel)
            if dst.exists():
                try:
                    dst.unlink()
                except Exception:
                    pass

        # 3. Undo files added or modified by failed later rounds
        for rel, h in sorted(now.items()):
            if rel in best_changed:
                continue
            if rel not in self.baseline_hashes:
                dst = self.workspace_dir / Path(rel)
                try:
                    if dst.exists():
                        dst.unlink()
                except Exception:
                    pass
            elif h != self.baseline_hashes[rel]:
                self._restore_baseline_file(rel)

        # 4. Restore baseline files accidentally deleted by failed later rounds
        for rel in sorted(self.baseline_hashes.keys()):
            if rel not in now and rel not in best_deleted:
                self._restore_baseline_file(rel)

        return True


# ---------------------------------------------------------------------------
# Load Configuration & Initialize State
# ---------------------------------------------------------------------------

start_ts = time.time()

scratch_dir = Path(args["scratch_dir"]).resolve()
artifact_dir = Path(args["artifact_dir"]).resolve()
scratch_dir.mkdir(parents=True, exist_ok=True)
artifact_dir.mkdir(parents=True, exist_ok=True)

contract_path = Path(args.get("contract_path") or (scratch_dir / "goal_contract.md")).resolve()
rubric_path = Path(args.get("rubric_path") or (scratch_dir / "rubric.md")).resolve()
plan_path = Path(args.get("plan_path") or (scratch_dir / "plan.json")).resolve()
plan_md_path = Path(args.get("plan_md_path") or (scratch_dir / "execution_plan.md")).resolve()
verification_path = (scratch_dir / "verification.txt").resolve()
summary_path = (scratch_dir / "run_summary.json").resolve()

if not contract_path.exists():
    raise FileNotFoundError(f"Missing Goal Contract: {contract_path}")
if not rubric_path.exists():
    raise FileNotFoundError(f"Missing Frozen Rubric: {rubric_path}")
if not plan_path.exists():
    raise FileNotFoundError(f"Missing Execution Plan JSON: {plan_path}")

plan = json.loads(plan_path.read_text(encoding="utf-8"))

workspace_dir_str = args.get("workspace_dir")
if workspace_dir_str is None:
    workspace_dir_str = WORKSPACES[0] if WORKSPACES else ""

deliverable_mode = args.get("deliverable_mode") or plan.get("deliverable_mode")
if deliverable_mode not in {"workspace", "candidate_file"}:
    deliverable_mode = "workspace" if workspace_dir_str else "candidate_file"

candidate_path = Path(
    args.get("candidate_path")
    or plan.get("candidate_path")
    or (scratch_dir / "candidate.md")
).resolve()

rubric_params = args.get("rubric_params") or plan.get("rubric_params") or parse_rubric_params_from_md(rubric_path)
if not rubric_params:
    raise ValueError("Could not determine frozen rubric parameter names from plan.json or rubric.md")

guardrails = plan.get("guardrails") or {}
target_score = int(args.get("target_score", guardrails.get("target_score", 9)))
max_rounds = int(args.get("max_rounds", guardrails.get("max_rounds", 10)))
stall_limit = int(args.get("stall_limit", guardrails.get("stall_limit", 2)))
max_replans = int(args.get("max_replans", guardrails.get("max_replans", 1)))
max_seconds = int(args.get("max_seconds", guardrails.get("max_seconds", 5400)))
max_agents = int(args.get("max_agents", guardrails.get("max_agents", 45)))
max_tokens = args.get("max_tokens", guardrails.get("max_tokens", None))
if max_tokens is not None:
    max_tokens = int(max_tokens)

is_visual = bool(args.get("is_visual", plan.get("is_visual", False)))
pure_image_deliverable = bool(args.get("pure_image_deliverable", plan.get("pure_image_deliverable", False)))
visual_hint = str(plan.get("visual_target_url_or_hint") or "").strip()

plan_models = plan.get("models") or {}
arg_models = args.get("models") or {}
models = {
    "architect": norm_model(arg_models.get("architect", plan_models.get("architect")), "inherit"),
    "builder": norm_model(arg_models.get("builder", plan_models.get("builder")), "inherit"),
    "verifier": norm_model(arg_models.get("verifier", plan_models.get("verifier")), "flash"),
    "critic": norm_model(arg_models.get("critic", plan_models.get("critic")), "inherit"),
    "confirmation_critic": norm_model(
        arg_models.get("confirmation_critic", plan_models.get("confirmation_critic")),
        "inherit",
    ),
}

critic_type_name = str(args.get("critic_type_name") or "grill-to-goal-critic").strip()
critic_uses_fallback = False

# Optional resume seed from previous summary if requested
seed_blockers = []
if args.get("resume_from_summary") and summary_path.exists():
    try:
        prev = json.loads(summary_path.read_text(encoding="utf-8"))
        seed_blockers = prev.get("remaining_blockers") or []
    except Exception:
        seed_blockers = []

checkpoint = CheckpointManager(
    deliverable_mode=deliverable_mode,
    scratch_dir=scratch_dir,
    artifact_dir=artifact_dir,
    workspace_dir=workspace_dir_str if deliverable_mode == "workspace" else None,
    candidate_path=candidate_path,
)

state = {
    "status": "RUNNING",
    "passed": False,
    "title": plan.get("title", "Grill-to-Goal Run"),
    "deliverable_mode": deliverable_mode,
    "target_score": target_score,
    "max_rounds": max_rounds,
    "rubric_params": rubric_params,
    "rounds_completed": 0,
    "best_round": None,
    "best_rank": None,
    "best_scores": None,
    "best_min": None,
    "best_avg": None,
    "best_restored": False,
    "replans_used": 0,
    "external_blocker": None,
    "history": [],
    "remaining_blockers": [],
    "deliverable_files": [],
    "screenshots": [],
    "tokens": {},
    "elapsed_seconds": 0.0,
}


def persist_summary():
    state["tokens"] = tokens_used()
    state["elapsed_seconds"] = round(time.time() - start_ts, 1)
    out = dict(state)
    out.pop("best_rank", None)
    summary_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


# ---------------------------------------------------------------------------
# Prompt Builders
# ---------------------------------------------------------------------------


def format_blockers_md(blockers):
    if not blockers:
        return "None."
    lines = []
    for b in blockers:
        lines.append(
            f"- **{b['parameter']} (scored {b['score']}/10):**\n"
            f"  - Weaknesses: {b.get('weaknesses', '')}\n"
            f"  - Required Fix to Reach {target_score}+: {b.get('required_fix', '')}"
        )
    return "\n".join(lines)


def build_initial_single_prompt(active_plan, tactical_note="", prior_blockers=None):
    ws_list = active_plan.get("workstreams") or []
    ws_text = json.dumps(ws_list, indent=2)
    target_instruction = (
        f"Write the complete, polished deliverable to `{candidate_path}`.\n"
        "CRITICAL HYGIENE: Keep the file completely neutral — zero round numbers, version labels, or 'revised draft' headings."
        if deliverable_mode == "candidate_file"
        else f"Implement the changes directly inside workspace `{workspace_dir_str}`."
    )
    blocker_block = ""
    if prior_blockers:
        blocker_block = f"\n## Prior Blockers to Resolve\n{format_blockers_md(prior_blockers)}\n"
    tactical_block = (
        f"\n## Updated Tactical Guidance (From Re-Plan — Supersedes Original Plan Where Conflicting)\n{tactical_note}\n"
        if tactical_note
        else ""
    )

    return f"""Implement the approved plan to satisfy every requirement of the Goal Contract and Frozen Rubric.

## Inputs to Read First
- Goal Contract: `{contract_path}`
- Frozen Rubric (target >= {target_score}/10 on every parameter): `{rubric_path}`
- Execution Plan: `{plan_md_path}`

## Deliverable Target
{target_instruction}

## Approved Workstreams
```json
{ws_text}
```
{tactical_block}{blocker_block}
## Rules
- Produce a complete, production-grade implementation — never placeholders or TODO stubs.
- Handle every edge case, error path, and verification requirement listed in the Goal Contract and Rubric.
- Do NOT write temporary scratch files inside the user's repository.
- If a genuine external blocker (missing credentials, unavailable external API, impossible requirement) prevents completion, set `external_blocker` clearly instead of guessing.
- Finish by returning JSON with `summary`, exact `files_touched`, and `external_blocker` (null if none).
"""


def build_workstream_prompt(ws, tactical_note=""):
    owned = ws.get("owned_paths") or []
    criteria = ws.get("acceptance_criteria") or []
    tactical_block = f"\n## Tactical Guidance\n{tactical_note}\n" if tactical_note else ""
    return f"""Implement ONLY your assigned parallel workstream `{ws.get('id')}: {ws.get('title')}`.

## Inputs to Read First
- Goal Contract: `{contract_path}`
- Frozen Rubric (target >= {target_score}/10): `{rubric_path}`
- Execution Plan: `{plan_md_path}`
- Workspace Root: `{workspace_dir_str}`

## Your Strict File Ownership Boundary
You may ONLY create or edit files inside these exact paths:
{json.dumps(owned, indent=2)}
NEVER modify any file outside your `owned_paths` (shared entrypoints/configs are wired in the Integration step right after parallel workstreams finish).

## Workstream Goal
{ws.get('goal', '')}

## Acceptance Criteria
{json.dumps(criteria, indent=2)}
{tactical_block}
## Rules
- Produce complete, production-grade code with zero placeholders or stubs.
- If a genuine external blocker prevents completion, set `external_blocker` clearly.
- Finish by returning JSON with `summary`, exact `files_touched`, and `external_blocker` (null if none).
"""


def build_integration_prompt(active_plan, ws_results):
    summary_json = json.dumps(ws_results, indent=2)
    return f"""Integrate the completed parallel workstreams cleanly inside workspace `{workspace_dir_str}`.

## Inputs to Read First
- Goal Contract: `{contract_path}`
- Frozen Rubric: `{rubric_path}`
- Execution Plan: `{plan_md_path}`

## Parallel Workstream Outputs
```json
{summary_json}
```

## Integration Steps
{active_plan.get('integration_steps') or 'Wire shared entrypoints, imports, exports, configs, and cross-module tests together so the entire deliverable builds and runs cleanly.'}

## Rules
- Fix any interface mismatches, missing exports, routing/config glue, or integration gaps across workstreams.
- Do NOT break or delete completed functionality from any workstream.
- Finish by returning JSON with `summary`, exact `files_touched`, and `external_blocker` (null if none).
"""


def build_refinement_prompt(blockers, passing_params, tactical_note=""):
    target_instruction = (
        f"Update `{candidate_path}` in place. CRITICAL HYGIENE: keep the file 100% neutral with zero round/version markers."
        if deliverable_mode == "candidate_file"
        else f"Fix the issues directly inside workspace `{workspace_dir_str}`."
    )
    tactical_block = f"\n## Tactical Guidance\n{tactical_note}\n" if tactical_note else ""
    return f"""Refine the deliverable to eliminate every independent evaluator blocker below while strictly preserving every strength that already passed.

## Inputs to Read First
- Goal Contract: `{contract_path}`
- Frozen Rubric (target >= {target_score}/10 on every parameter): `{rubric_path}`
- Latest Objective Verification Log: `{verification_path}`

## Deliverable Target
{target_instruction}

## Parameters Already Passing (>= {target_score}/10) — DO NOT REGRESS THESE
{json.dumps(passing_params, indent=2)}

## Exact Blockers to Eliminate
{format_blockers_md(blockers)}
{tactical_block}
## Rules
- Fix EVERY cited weakness and verify edge cases cleanly — do not take shortcuts or paper over symptoms.
- Never leave temporary scratch files in the workspace.
- If a blocker genuinely cannot be solved without user credentials/action, set `external_blocker` clearly.
- Finish by returning JSON with `summary`, exact `files_touched`, and `external_blocker` (null if none).
"""


def build_verifier_prompt(active_plan, round_num: int):
    cmds = active_plan.get("verification_commands") or []
    screenshot_target = artifact_dir / f"grill_to_goal_round_{round_num}.png"
    visual_block = ""
    if is_visual:
        visual_block = f"""
## Visual Capture (User Review Carousel)
- This task has a visual surface (`is_visual = true`).
- Target hint: `{visual_hint or 'Render the live web app / HTML / generated visual output'}`
- Capture a clean screenshot of the rendered result (using the `browser` subagent for web/HTML UIs, or copying the generated image/chart output) and save it to:
  `{screenshot_target}`
- Log any browser console errors, failed network requests, or layout crashes into `{verification_path}`.
- Return `{screenshot_target}` as `screenshot_path` (or null if capture failed, noting why in `verification.txt`).
"""
    mode_block = (
        f"Deliverable is a standalone file at `{candidate_path}`. Verify the file exists, is non-empty, contains zero round/version/draft labels, and run any verification checks below."
        if deliverable_mode == "candidate_file"
        else f"Deliverable is inside workspace `{workspace_dir_str}`. Run every verification command below inside the workspace."
    )
    return f"""Run objective verification checks and write full, verbatim command outputs to `{verification_path}`.

## Mode & Scope
{mode_block}

## Verification Commands to Execute
```json
{json.dumps(cmds, indent=2)}
```
(If the list is empty on a code project, detect and run the project's actual test/typecheck/build/lint commands; on a pure document/prose task, verify structural completeness, constraints, formatting, and factual/link checks.)
{visual_block}
## Mandatory Output File (`{verification_path}`)
Overwrite `{verification_path}` with:
1. Each exact command executed (and working directory)
2. Exact exit code
3. Verbatim stdout/stderr (no fabricated or summarized passes!)
4. Note: NEVER write round numbers, attempt numbers, or score history inside `{verification_path}` — keep the log purely factual and neutral.

## Finish JSON
Return:
- `checks_passed`: true only if every objective check exited cleanly with zero failures
- `summary`: concise factual summary of check results
- `deliverable_files`: list of exact absolute paths of the key deliverable files to inspect
- `screenshot_path`: exact saved screenshot path if captured, else null
- `external_blocker`: string ONLY if an external environment/credential/service blocker prevented running checks; else null
"""


def build_blind_critic_prompt(files_to_inspect, include_fallback_rules=False):
    """Strictly neutral prompt — NEVER includes round #, history, scores, or author notes."""
    files_md = "\n".join(f"- `{p}`" for p in files_to_inspect)
    params_md = "\n".join(f"- `{p}`" for p in rubric_params)
    prefix = f"{FALLBACK_CRITIC_RULES}\n---\n\n" if include_fallback_rules else ""
    return f"""{prefix}Evaluate the candidate deliverable strictly against the Goal Contract and Frozen Rubric below. Read every referenced file directly before scoring.

## Goal Contract
Read verbatim at:
- `{contract_path}`

## Frozen Rubric
Read verbatim at:
- `{rubric_path}`

## Exact Frozen Parameter Names (Use Verbatim in Your JSON `scores` Array)
{params_md}

## Deliverable Files to Inspect
Read these exact file(s) directly:
{files_md}

## Objective Verification Evidence
Read verbatim command outputs and exit codes at:
- `{verification_path}`

Return your ruthless, evidence-backed integer 1-10 evaluation strictly via your `finish` JSON tool.
"""


def build_replan_prompt(active_plan, history, best_round, best_scores):
    return f"""The autonomous execution loop has stalled ({stall_limit} consecutive rounds without beating the best checkpoint). You are the Read-Only Architect Re-Planner. Do NOT edit any files.

## Locked Files (MUST NOT CHANGE)
- Goal Contract: `{contract_path}`
- Frozen Rubric: `{rubric_path}`
- Workspace Root: `{workspace_dir_str or 'NONE (candidate_file mode)'}`

## Current Plan
```json
{json.dumps(active_plan, indent=2)}
```

## Best Checkpoint So Far
- Restored to Best Round: `{best_round}`
- Best Scores: `{json.dumps(best_scores)}`

## Stalled Round History & Critic Blockers
```json
{json.dumps(history[-4:], indent=2)}
```

## Your Task
1. Inspect the deliverable files and verification log directly to diagnose the root cause of the plateau/regression.
2. Determine if this is a genuine `external_blocker` (unsolvable without user input/credentials) — if so, set `external_blocker` and explain clearly.
3. Otherwise, produce an improved tactical execution plan (`execution_mode`, `workstreams` with strictly disjoint `owned_paths` if `"parallel"`, `integration_steps`, `verification_commands`, and concrete `tactical_instructions`) that resolves the root cause without weakening the locked Goal Contract or Rubric.
"""


# ---------------------------------------------------------------------------
# Critic Invocation Helper (With Safe Read-Only Fallback)
# ---------------------------------------------------------------------------


async def run_blind_critic(files_to_inspect, model_tier):
    global critic_type_name, critic_uses_fallback

    prompt = build_blind_critic_prompt(
        files_to_inspect,
        include_fallback_rules=critic_uses_fallback,
    )

    try:
        raw = await agent(
            prompt,
            schema=CRITIC_SCHEMA,
            role="Independent Critic",
            type_name=critic_type_name,
            model=model_tier,
        )
    except BudgetExceeded:
        raise
    except Exception as e:
        if critic_type_name != "research":
            log(f"Critic type '{critic_type_name}' failed ({e}); falling back to read-only 'research' agent.")
            critic_type_name = "research"
            critic_uses_fallback = True
            prompt = build_blind_critic_prompt(files_to_inspect, include_fallback_rules=True)
            raw = await agent(
                prompt,
                schema=CRITIC_SCHEMA,
                role="Independent Critic",
                type_name="research",
                model=model_tier,
            )
        else:
            raise

    ev = evaluate_critic_payload(raw, rubric_params, target_score)

    # One neutral retry if the critic omitted any frozen parameter
    if ev["missing_params"]:
        log(f"Critic omitted parameters {ev['missing_params']}; running 1 fresh neutral retry.")
        raw_retry = await agent(
            build_blind_critic_prompt(files_to_inspect, include_fallback_rules=critic_uses_fallback),
            schema=CRITIC_SCHEMA,
            role="Independent Critic",
            type_name=critic_type_name,
            model=model_tier,
        )
        ev = evaluate_critic_payload(raw_retry, rubric_params, target_score)

    return ev


# ---------------------------------------------------------------------------
# Main Autonomous Loop (Executed Inside with_budget)
# ---------------------------------------------------------------------------


async def execute_loop(scope):
    active_plan = dict(plan)
    stalled_rounds = 0
    needs_full_plan_build = True
    tactical_note = ""
    last_blockers = list(seed_blockers)
    last_passing_params = []

    phase("Baseline Snapshot")
    checkpoint.capture_baseline()
    log(
        f"Started Grill-to-Goal loop | mode={deliverable_mode} | target>={target_score} "
        f"| max_rounds={max_rounds} | stall_limit={stall_limit} | max_replans={max_replans}"
    )
    persist_summary()

    for round_num in range(1, max_rounds + 1):
        phase(f"Round {round_num}/{max_rounds} — Build")
        build_summary = ""
        build_mode_used = "refinement"

        if needs_full_plan_build:
            workstreams = active_plan.get("workstreams") or []
            exec_mode = active_plan.get("execution_mode", "single")
            can_parallel = (
                deliverable_mode == "workspace"
                and exec_mode == "parallel"
                and paths_are_disjoint(workstreams)
            )

            if can_parallel:
                build_mode_used = f"parallel({len(workstreams)})"
                log(f"Round {round_num}: launching {len(workstreams)} parallel workstreams with disjoint owned_paths.")
                ws_results = await parallel(
                    workstreams,
                    lambda ws: agent(
                        build_workstream_prompt(ws, tactical_note=tactical_note),
                        schema=BUILDER_SCHEMA,
                        role=f"Builder: {ws.get('title', ws.get('id', 'Track'))}",
                        type_name="self",
                        model=models["builder"],
                    ),
                )
                for ws, res in zip(workstreams, ws_results):
                    blk = clean_blocker(res.get("external_blocker"))
                    if blk:
                        state["status"] = "EXTERNAL_BLOCKER"
                        state["external_blocker"] = f"Workstream {ws.get('id')}: {blk}"
                        if state["best_round"] is not None:
                            state["best_restored"] = checkpoint.restore_best()
                        log(f"External blocker reported: {state['external_blocker']}")
                        return

                phase(f"Round {round_num}/{max_rounds} — Integrate")
                integ = await agent(
                    build_integration_prompt(active_plan, ws_results),
                    schema=BUILDER_SCHEMA,
                    role="Integration Builder",
                    type_name="self",
                    model=models["builder"],
                )
                blk = clean_blocker(integ.get("external_blocker"))
                if blk:
                    state["status"] = "EXTERNAL_BLOCKER"
                    state["external_blocker"] = f"Integration: {blk}"
                    if state["best_round"] is not None:
                        state["best_restored"] = checkpoint.restore_best()
                    log(f"External blocker reported: {state['external_blocker']}")
                    return
                build_summary = integ.get("summary", "Completed parallel build and integration")
            else:
                if exec_mode == "parallel" and deliverable_mode == "workspace" and len(workstreams) > 1:
                    log("Parallel workstream paths overlapped; falling back cleanly to single Builder.")
                build_mode_used = "single"
                res = await agent(
                    build_initial_single_prompt(
                        active_plan,
                        tactical_note=tactical_note,
                        prior_blockers=last_blockers if round_num == 1 else None,
                    ),
                    schema=BUILDER_SCHEMA,
                    role="Builder",
                    type_name="self",
                    model=models["builder"],
                )
                blk = clean_blocker(res.get("external_blocker"))
                if blk:
                    state["status"] = "EXTERNAL_BLOCKER"
                    state["external_blocker"] = f"Builder: {blk}"
                    if state["best_round"] is not None:
                        state["best_restored"] = checkpoint.restore_best()
                    log(f"External blocker reported: {state['external_blocker']}")
                    return
                build_summary = res.get("summary", "Completed build")

            needs_full_plan_build = False
            tactical_note = ""
        else:
            res = await agent(
                build_refinement_prompt(
                    blockers=last_blockers,
                    passing_params=last_passing_params,
                    tactical_note=tactical_note,
                ),
                schema=BUILDER_SCHEMA,
                role="Refinement Builder",
                type_name="self",
                model=models["builder"],
            )
            blk = clean_blocker(res.get("external_blocker"))
            if blk:
                state["status"] = "EXTERNAL_BLOCKER"
                state["external_blocker"] = f"Refinement Builder: {blk}"
                if state["best_round"] is not None:
                    state["best_restored"] = checkpoint.restore_best()
                log(f"External blocker reported: {state['external_blocker']}")
                return
            build_summary = res.get("summary", "Refined deliverable based on critic feedback")
            tactical_note = ""

        # --- Objective Verification ---
        phase(f"Round {round_num}/{max_rounds} — Verify")
        ver = await agent(
            build_verifier_prompt(active_plan, round_num),
            schema=VERIFIER_SCHEMA,
            role="Objective Verifier",
            type_name="self",
            model=models["verifier"],
        )
        ver_blk = clean_blocker(ver.get("external_blocker"))
        if ver_blk:
            state["status"] = "EXTERNAL_BLOCKER"
            state["external_blocker"] = f"Verifier: {ver_blk}"
            if state["best_round"] is not None:
                state["best_restored"] = checkpoint.restore_best()
            log(f"External blocker reported during verification: {state['external_blocker']}")
            return

        if not verification_path.exists():
            verification_path.write_text(
                f"Verifier summary: {ver.get('summary', 'No log written')}\nchecks_passed={ver.get('checks_passed')}\n",
                encoding="utf-8",
            )

        # Assemble neutral deliverable file list for blind critic
        if deliverable_mode == "candidate_file":
            files_to_inspect = [str(candidate_path)]
        else:
            candidate_set = []
            seen_norm = set()
            for p_str in (ver.get("deliverable_files") or []) + checkpoint.changed_files_since_baseline():
                if not p_str:
                    continue
                p = Path(p_str)
                if not p.is_absolute() and workspace_dir_str:
                    p = (Path(workspace_dir_str) / p).resolve()
                else:
                    p = p.resolve()
                if not p.exists() or not p.is_file():
                    continue
                # Exclude scratch/artifact files and exclude UI screenshots unless pure_image_deliverable
                if is_subpath(p, scratch_dir):
                    continue
                if is_subpath(p, artifact_dir) and not pure_image_deliverable:
                    continue
                if not pure_image_deliverable and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
                    if "grill_to_goal_round_" in p.name:
                        continue
                key = str(p).lower() if os.name == "nt" else str(p)
                if key not in seen_norm:
                    seen_norm.add(key)
                    candidate_set.append(str(p))
            files_to_inspect = candidate_set[:60]
            if not files_to_inspect:
                files_to_inspect = [workspace_dir_str]

        state["deliverable_files"] = files_to_inspect

        # --- Blind Critic #1 ---
        phase(f"Round {round_num}/{max_rounds} — Blind Critic")
        c1 = await run_blind_critic(files_to_inspect, models["critic"])
        log(
            f"Round {round_num} Critic #1 | min={c1['min_score']} avg={c1['avg_score']} "
            f"pass={c1['passed']} | scores={c1['scores']}"
        )

        if c1["external_blocker"]:
            state["status"] = "EXTERNAL_BLOCKER"
            state["external_blocker"] = f"Critic: {c1['external_blocker']}"
            log(f"External blocker reported by critic: {state['external_blocker']}")
            return

        # --- Automatic 2nd Independent Confirmation Critic (ONLY when Critic #1 passes!) ---
        confirmation_run = False
        c2 = None
        if c1["passed"]:
            confirmation_run = True
            phase(f"Round {round_num}/{max_rounds} — Confirmation Audit")
            c2 = await run_blind_critic(files_to_inspect, models["confirmation_critic"])
            log(
                f"Round {round_num} Critic #2 (Confirmation) | min={c2['min_score']} avg={c2['avg_score']} "
                f"pass={c2['passed']} | scores={c2['scores']}"
            )
            if c2["external_blocker"]:
                state["status"] = "EXTERNAL_BLOCKER"
                state["external_blocker"] = f"Confirmation Critic: {c2['external_blocker']}"
                return
            effective = merge_dual_critic(c1, c2, rubric_params, target_score)
        else:
            effective = {
                "scores": c1["scores"],
                "min_score": c1["min_score"],
                "avg_score": c1["avg_score"],
                "count_pass": c1["count_pass"],
                "passed": False,
                "rank": c1["rank"],
                "blockers": c1["blockers"],
            }

        screenshot_path = ver.get("screenshot_path")
        if screenshot_path and Path(screenshot_path).exists():
            state["screenshots"].append(
                {
                    "round": round_num,
                    "path": str(Path(screenshot_path).resolve()),
                    "min_score": effective["min_score"],
                    "avg_score": effective["avg_score"],
                    "key_changes": build_summary,
                }
            )

        round_entry = {
            "round": round_num,
            "mode": build_mode_used,
            "key_changes": build_summary,
            "checks_passed": bool(ver.get("checks_passed")),
            "critic1_scores": c1["scores"],
            "critic1_min": c1["min_score"],
            "critic1_avg": c1["avg_score"],
            "confirmation_run": confirmation_run,
            "critic2_scores": c2["scores"] if c2 else None,
            "critic2_min": c2["min_score"] if c2 else None,
            "critic2_avg": c2["avg_score"] if c2 else None,
            "effective_scores": effective["scores"],
            "effective_min": effective["min_score"],
            "effective_avg": effective["avg_score"],
            "passed": effective["passed"],
            "screenshot_path": screenshot_path,
            "replan_triggered": False,
        }
        state["history"].append(round_entry)
        state["rounds_completed"] = round_num

        # --- Best Checkpoint & Stall Tracking ---
        if state["best_rank"] is None or effective["rank"] > state["best_rank"]:
            checkpoint.save_best(round_num)
            state["best_round"] = round_num
            state["best_rank"] = effective["rank"]
            state["best_scores"] = effective["scores"]
            state["best_min"] = effective["min_score"]
            state["best_avg"] = effective["avg_score"]
            state["remaining_blockers"] = effective["blockers"]
            stalled_rounds = 0
            log(f"New best checkpoint saved at Round {round_num} (min={effective['min_score']}, avg={effective['avg_score']}).")
        else:
            stalled_rounds += 1
            log(
                f"Round {round_num} did not beat best checkpoint Round {state['best_round']} "
                f"(stalled_rounds={stalled_rounds}/{stall_limit})."
            )

        persist_summary()

        # --- Stop Conditions (Checked in Strict Order) ---
        if effective["passed"]:
            state["status"] = "PASSED"
            state["passed"] = True
            state["remaining_blockers"] = []
            log(f"DUAL-CRITIC PASS achieved in Round {round_num}!")
            return

        last_blockers = effective["blockers"]
        last_passing_params = [p for p, s in effective["scores"].items() if s >= target_score]

        if stalled_rounds >= stall_limit:
            if state["replans_used"] < max_replans and round_num < max_rounds:
                state["replans_used"] += 1
                round_entry["replan_triggered"] = True
                stalled_rounds = 0
                phase(f"Re-Plan #{state['replans_used']} (After Round {round_num} Stall)")
                restored = checkpoint.restore_best()
                log(
                    f"Stall threshold reached; restored best checkpoint (Round {state['best_round']}, ok={restored}) "
                    f"and invoking Read-Only Architect Re-Planner."
                )
                replan = await agent(
                    build_replan_prompt(active_plan, state["history"], state["best_round"], state["best_scores"]),
                    schema=REPLAN_SCHEMA,
                    role="Architect Re-Planner",
                    type_name="research",
                    model=models["architect"],
                )
                rp_blk = clean_blocker(replan.get("external_blocker"))
                if rp_blk:
                    state["status"] = "EXTERNAL_BLOCKER"
                    state["external_blocker"] = f"Architect Re-Planner: {rp_blk}"
                    state["best_restored"] = restored
                    return

                active_plan["execution_mode"] = replan["execution_mode"]
                if replan.get("workstreams"):
                    active_plan["workstreams"] = replan["workstreams"]
                active_plan["integration_steps"] = replan.get("integration_steps", "")
                if replan.get("verification_commands"):
                    active_plan["verification_commands"] = replan["verification_commands"]
                tactical_note = f"Diagnosis: {replan['diagnosis']}\nTactical Plan: {replan['tactical_instructions']}"
                (scratch_dir / f"plan_replan_{state['replans_used']}.json").write_text(
                    json.dumps(replan, indent=2),
                    encoding="utf-8",
                )
                needs_full_plan_build = True
                log(f"Re-Plan #{state['replans_used']} complete: {replan['diagnosis']}")
                persist_summary()
                continue
            else:
                state["status"] = "STALLED"
                state["best_restored"] = checkpoint.restore_best()
                log(
                    f"Paused after Round {round_num}: stalled {stall_limit} rounds with "
                    f"{state['replans_used']}/{max_replans} re-plans used. Best checkpoint Round {state['best_round']} restored."
                )
                return

    # Loop exited naturally after max_rounds without dual-critic pass
    state["status"] = "ROUND_CAP"
    if state["best_round"] is not None and state["best_round"] != state["rounds_completed"]:
        state["best_restored"] = checkpoint.restore_best()
    log(f"Reached max_rounds={max_rounds}; best checkpoint is Round {state['best_round']}.")


# ---------------------------------------------------------------------------
# Entrypoint With Hard Budget Guardrails
# ---------------------------------------------------------------------------

budget_kwargs = {
    "max_seconds": max_seconds,
    "max_agents": max_agents,
}
if max_tokens is not None and max_tokens > 0:
    budget_kwargs["max_tokens"] = max_tokens

try:
    await with_budget(execute_loop, **budget_kwargs)
except BudgetExceeded as e:
    state["status"] = "BUDGET_EXCEEDED"
    state["external_blocker"] = f"Workflow budget reached: {e}"
    if state["best_round"] is not None:
        state["best_restored"] = checkpoint.restore_best()
    log(f"Budget exceeded ({e}); restored best checkpoint Round {state['best_round']}.")
except Exception as e:
    state["status"] = "ERROR"
    state["external_blocker"] = f"Workflow error: {e}"
    if state["best_round"] is not None:
        state["best_restored"] = checkpoint.restore_best()
    log(f"Workflow error ({e}); restored best checkpoint Round {state['best_round']}.")
finally:
    final_summary = persist_summary()

print(json.dumps(final_summary, indent=2))
