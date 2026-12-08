"""A Python model of Codex's exec policy (codex-rs/execpolicy).

Codex rules are Starlark calls like
    prefix_rule(pattern=["git", ["status", "diff"]], decision="allow",
                match=["git status"], not_match=["git push"])
Rules match TOKENS in order (a list element means alternatives); decisions are
allow | prompt | forbidden; and match / not_match examples are checked when
the policy loads, so a wrong rule fails at startup instead of in production.
The approval prompt Codex gives the model says a command is split into
segments at |, &&, ||, ; and subshells, each segment is checked on its own,
and commands using redirection, substitution, env assignments or globs are
not evaluated against rules at all.
Run: python execpolicy_mini.py
"""
import re, shlex
from dataclasses import dataclass, field

SEVERITY = {"allow": 0, "prompt": 1, "forbidden": 2}

@dataclass
class PrefixRule:
    pattern: list
    decision: str = "allow"
    justification: str = ""
    match: list = field(default_factory=list)
    not_match: list = field(default_factory=list)

    def matches(self, tokens: list[str]) -> bool:
        if len(tokens) < len(self.pattern):
            return False
        for want, got in zip(self.pattern, tokens):
            if (got not in want) if isinstance(want, list) else (got != want):
                return False
        return True

def toks(x): return x if isinstance(x, list) else shlex.split(x)

class Policy:
    def __init__(self, rules: list[PrefixRule]):
        for r in rules:                        # load-time self tests
            for ex in r.match:
                assert r.matches(toks(ex)), f"rule {r.pattern} should match {ex!r}"
            for ex in r.not_match:
                assert not r.matches(toks(ex)), f"rule {r.pattern} should NOT match {ex!r}"
        self.rules = rules

    def check_segment(self, tokens):
        hits = [r for r in self.rules if r.matches(tokens)]
        if not hits: return "no-rule", None
        worst = max(hits, key=lambda r: SEVERITY[r.decision])   # strictest matching rule wins
        return worst.decision, worst

    def check(self, command: str) -> tuple[str, list]:
        if re.search(r"[<>]|\$\(|`|(^|\s)\w+=|[*?]", command):
            return "not-evaluated (advanced shell feature)", []
        segments = [s.strip() for s in re.split(r"\|\||&&|\||;", command) if s.strip()]
        results = [(s, *self.check_segment(shlex.split(s))) for s in segments]
        decisions = [d for _, d, _ in results]
        if "forbidden" in decisions: overall = "forbidden"
        elif "no-rule" in decisions or "prompt" in decisions: overall = "needs approval (sandboxed or asked)"
        else: overall = "allow"
        return overall, results

if __name__ == "__main__":
    policy = Policy([
        PrefixRule(["git", ["status", "diff", "log"]], "allow", "read-only git",
                   match=["git status", "git log --oneline"], not_match=["git push"]),
        PrefixRule(["git", "push"], "prompt", "pushing publishes code", match=["git push origin main"]),
        PrefixRule(["rm", "-rf"], "forbidden", "Use `trash` instead of rm -rf.", match=["rm -rf build"]),
        PrefixRule(["pytest"], "allow", match=["pytest -q"]),
    ])
    print("policy loaded: every match/not_match example verified\n")
    for cmd in ["git status", "pytest -q && git push origin main", "git diff | tee out.txt",
                "pytest -q; rm -rf build", "echo $(cat ~/.ssh/id_rsa)", "FOO=1 pytest"]:
        overall, segs = policy.check(cmd)
        print(f"{cmd!r:<40} -> {overall}")
        for s, d, r in segs:
            print(f"      segment {s!r:<24} {d}" + (f"  ({r.justification})" if r and r.justification else ""))
    try:
        Policy([PrefixRule(["git", "push"], "allow", not_match=["git push --force"])])
    except AssertionError as e:
        print("\nbad rule rejected at load time:", e)
