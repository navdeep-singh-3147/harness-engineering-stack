"""When to compact, what to ask for, and how to check the summary.

  1. trigger(): compute the compaction threshold from the window, the output
     reserve and the largest tool result you allow -- not a magic 80%.
  2. SUMMARY_PROMPT: a structured template with required sections.
  3. lint(): extract identifiers (paths, symbols, error codes, ids, numbers with
     units) from the span being compacted and report which ones the summary lost.
Run: python compaction_lint.py
"""
import re

def trigger(window: int, max_output: int, max_tool_result: int, summary_budget: int) -> int:
    """Compact when the NEXT step might not fit: the model's reply, one more
    capped tool result, and room to run the summary call itself."""
    return window - max_output - max_tool_result - summary_budget

SUMMARY_PROMPT = """Summarize the conversation so far for your own future use. You will lose
access to everything except this summary and the last few messages.
Use exactly these sections:
## Goal            - the user's request, in their words where possible
## Constraints     - every rule the user or instruction files set (verbatim)
## Decisions       - what was decided and why
## Files touched   - every path read or changed, with one line on what changed
## State           - what has been run and its result (commands, exit codes, test counts)
## Open items      - what is left to do, in order
## Identifiers     - exact ids, error codes, versions, URLs still relevant
Do not paraphrase identifiers. Do not invent progress."""

PATTERNS = {
    "path":    r"(?<![\w/])(?:[\w.-]+/)+[\w.-]+\.\w+|\b[\w-]+\.(?:py|ts|js|go|rs|md|toml|json|yaml|yml|sql)\b",
    "symbol":  r"\b[a-z_][a-z0-9_]*\(\)|\b[A-Z][a-zA-Z0-9]+(?:Error|Exception)\b",
    "ticket":  r"\b[A-Z]{2,}-\d+\b",
    "version": r"\bv\d+(?:\.\d+)*\b",
    "number":  r"\b\d+(?:\.\d+)?\s?(?:ms|s|MB|GB|%)",
}

def identifiers(text: str) -> dict[str, set[str]]:
    return {k: set(re.findall(p, text)) for k, p in PATTERNS.items()}

def lint(compacted_span: str, summary: str) -> dict[str, list[str]]:
    """Identifiers present in the span but absent from the summary."""
    return {k: sorted(v - {x for x in v if x in summary})
            for k, v in identifiers(compacted_span).items() if v - {x for x in v if x in summary}}

SPAN = """user: The login tests fail since v2.3.1. Ticket AUTH-4412. Never edit tests/.
assistant: [read src/auth/token.py] expiry uses seconds; refresh_token() compares with ms.
tool: pytest tests/test_token.py -> 2 failed: TokenExpiredError after 900 s
assistant: [edit src/auth/token.py] convert ttl to ms in refresh_token()
tool: pytest -q -> 41 passed, 2 failed (tests/test_session.py)
assistant: [read src/auth/session.py] session cache TTL also 900 s, same unit bug
"""

LOSSY = """The user reported failing login tests. I found a unit bug in the token code
and fixed it. Some session tests still fail; the session code has a similar issue."""

GOOD = """## Goal
Fix login tests failing since v2.3.1 (AUTH-4412).
## Constraints
"Never edit tests/."
## Decisions
Root cause: seconds vs ms. Fixed refresh_token() in src/auth/token.py to convert ttl to ms.
## Files touched
src/auth/token.py (fixed); src/auth/session.py (read, same bug, not yet fixed)
## State
pytest -q: 41 passed, 2 failed in tests/test_session.py; earlier TokenExpiredError after 900 s.
## Open items
1. Apply the same ms conversion in src/auth/session.py  2. re-run tests/test_session.py
## Identifiers
AUTH-4412, v2.3.1, TokenExpiredError, tests/test_token.py"""

if __name__ == "__main__":
    for w, out, tool, summ in [(200_000, 16_000, 8_000, 12_000), (1_000_000, 32_000, 8_000, 20_000), (128_000, 8_000, 8_000, 8_000)]:
        t = trigger(w, out, tool, summ)
        print(f"window {w:>9,}: compact above {t:>9,} tokens ({t / w:.0%} of window)")
    print("\nlint, lossy summary:")
    for k, v in lint(SPAN, LOSSY).items(): print(f"  missing {k:<8} {v}")
    print("lint, structured summary:", lint(SPAN, GOOD) or "nothing missing")
