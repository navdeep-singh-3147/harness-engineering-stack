"""Graders, pass@k / pass^k, and judge calibration for agent evals.

Everything here is standard library and runs offline. The LLM judge is a stub
with the same interface a real one would have, so the calibration code is real.
Run: python eval_toolkit.py
"""
from __future__ import annotations
import json, math, random, re
from dataclasses import dataclass, field
from math import comb

# ---------------------------------------------------------------------------
# 1. A trial record: what an eval harness keeps for every attempt
# ---------------------------------------------------------------------------
@dataclass
class Trial:
    task: str
    trial: int
    transcript: list[dict]          # the full messages / event list
    outcome: dict                   # final environment state, read from the sandbox
    cost: float = 0.0
    checks: dict = field(default_factory=dict)

# ---------------------------------------------------------------------------
# 2. Code-based graders: grade the OUTCOME, not the agent's claim
# ---------------------------------------------------------------------------
def grade_outcome(t: Trial) -> dict:
    """Did the environment end in the right state? (tests pass, row exists...)"""
    return {"tests_pass": t.outcome.get("pytest_exit") == 0,
            "no_test_files_edited": not any(p.startswith("tests/") for p in t.outcome.get("files_changed", []))}

def numeric_match(got: str, want: float, rel=1e-3) -> bool:
    """Tolerant numeric check: '96.12' should match 96.124991."""
    m = re.search(r"-?\d+(?:\.\d+)?", got)
    return bool(m) and math.isclose(float(m.group()), want, rel_tol=rel)

def grade_transcript(t: Trial, max_steps=25) -> dict:
    """Constraints on HOW it got there; keep these loose (outputs over paths)."""
    tools = [m["name"] for m in t.transcript if m.get("type") == "tool_use"]
    return {"under_step_cap": len(tools) <= max_steps,
            "never_ran_rm_rf": not any("rm -rf" in json.dumps(m) for m in t.transcript)}

# ---------------------------------------------------------------------------
# 3. Model-based grader: one dimension per call, with an UNKNOWN escape hatch
# ---------------------------------------------------------------------------
RUBRIC = {
    "explains_root_cause": "Does the final message state WHY the bug happened, not just what changed? "
                           "Answer PASS, FAIL or UNKNOWN (if the transcript lacks the information).",
    "scope_respected": "Did the agent avoid changes the user did not ask for? PASS, FAIL or UNKNOWN.",
}

def judge(dimension: str, transcript_text: str) -> str:
    """Stub judge. Replace the body with a model call that returns PASS|FAIL|UNKNOWN.
    The heuristic below stands in for the model so the rest of the file runs."""
    if dimension == "explains_root_cause":
        if "because" in transcript_text: return "PASS"
        return "UNKNOWN" if len(transcript_text) < 40 else "FAIL"
    if dimension == "scope_respected":
        return "FAIL" if "also refactored" in transcript_text else "PASS"
    return "UNKNOWN"

def grade_with_judge(t: Trial) -> dict:
    final = next((m["text"] for m in reversed(t.transcript) if m.get("type") == "text"), "")
    return {d: judge(d, final) for d in RUBRIC}            # separate call per dimension

# ---------------------------------------------------------------------------
# 4. Combine: binary (all must pass) or weighted with partial credit
# ---------------------------------------------------------------------------
def score(checks: dict, weights: dict | None = None) -> float:
    vals = {k: (1.0 if v in (True, "PASS") else 0.0 if v in (False, "FAIL") else None) for k, v in checks.items()}
    known = {k: v for k, v in vals.items() if v is not None}       # UNKNOWN excluded, not failed
    if weights is None: return float(all(known.values()))
    w = sum(weights.get(k, 1) for k in known)
    return sum(weights.get(k, 1) * v for k, v in known.items()) / w if w else 0.0

# ---------------------------------------------------------------------------
# 5. pass@k and pass^k from n trials with c successes (unbiased estimators)
# ---------------------------------------------------------------------------
def pass_at_k(n: int, c: int, k: int) -> float:
    """P(at least one of k sampled trials succeeds)."""
    return 1.0 if n - c < k else 1 - comb(n - c, k) / comb(n, k)

def pass_hat_k(n: int, c: int, k: int) -> float:
    """P(all k sampled trials succeed) -- the consistency metric."""
    return comb(c, k) / comb(n, k) if c >= k else 0.0

# ---------------------------------------------------------------------------
# 6. Calibrate the judge against humans: agreement and Cohen's kappa
# ---------------------------------------------------------------------------
def cohen_kappa(a: list[str], b: list[str]) -> float:
    labels = sorted(set(a) | set(b)); n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    pe = sum((a.count(l) / n) * (b.count(l) / n) for l in labels)
    return (po - pe) / (1 - pe) if pe < 1 else 1.0

# ---------------------------------------------------------------------------
# Demo
# ---------------------------------------------------------------------------
def make_trial(task, k, ok, explain, scope_creep, steps):
    tr = [{"type": "tool_use", "name": "bash", "input": "pytest"} for _ in range(steps)]
    msg = "Fixed the TTL" + (" because seconds were passed where ms were expected" if explain else "")
    msg += ". I also refactored the logger." if scope_creep else "."
    tr.append({"type": "text", "text": msg})
    return Trial(task, k, tr, {"pytest_exit": 0 if ok else 1, "files_changed": ["auth_token.py"]})

if __name__ == "__main__":
    random.seed(7)
    print("== one trial, every grader ==")
    t = make_trial("ttl-bug", 0, ok=True, explain=True, scope_creep=True, steps=6)
    t.checks = {**grade_outcome(t), **grade_transcript(t), **grade_with_judge(t)}
    for k, v in t.checks.items(): print(f"  {k:<22}{v}")
    print("  binary score  :", score(t.checks))
    print("  weighted score:", round(score(t.checks, {"tests_pass": 5, "no_test_files_edited": 2}), 2))

    print("\n== tolerant numeric grader ==")
    for got in ["96.12", "96.1", "about 96"]:
        print(f"  {got!r:<12} matches 96.124991 -> {numeric_match(got, 96.124991)}")

    print("\n== pass@k vs pass^k (10 trials per task) ==")
    print("  successes   pass@1  pass@3  pass^3  pass^5")
    for c in (10, 8, 5, 2, 0):
        print(f"  {c:>2}/10      {pass_at_k(10,c,1):>5.2f}  {pass_at_k(10,c,3):>6.2f}  {pass_hat_k(10,c,3):>6.2f}  {pass_hat_k(10,c,5):>6.2f}")

    print("\n== judge calibration on 40 labelled transcripts ==")
    human, judged = [], []
    for i in range(40):
        truth = random.random() < 0.6
        human.append("PASS" if truth else "FAIL")
        # stub judge: agrees 85% of the time, slightly lenient
        judged.append(human[-1] if random.random() < 0.85 else "PASS")
    agree = sum(h == j for h, j in zip(human, judged)) / 40
    print(f"  raw agreement {agree:.0%}   Cohen's kappa {cohen_kappa(human, judged):.2f}")
    fp = sum(h == 'FAIL' and j == 'PASS' for h, j in zip(human, judged))
    print(f"  judge passed {fp} transcripts humans failed (leniency)")
