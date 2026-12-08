"""Two Hermes Agent mechanisms, modelled in Python from its source.

1. Compression planning (agent/context_compressor.py): compress when the
   prompt passes threshold_percent of the window (default 0.50, floored to
   0.75 for windows under 512k so compaction does not re-fire every turn),
   keep the first 3 and last 20 messages verbatim, aim the summary at 20% of
   the compressed span.
2. Skill lifecycle (tools/skill_usage.py, agent/curator.py): only skills the
   agent created itself are curated; they move active -> stale -> archived by
   usage timestamps; pinned skills never move; archive, never delete.
Run: python hermes_patterns.py
"""
from dataclasses import dataclass

SMALL_WINDOW, SMALL_FLOOR = 512_000, 0.75

def threshold(window: int, base=0.50) -> int:
    pct = max(base, SMALL_FLOOR) if window < SMALL_WINDOW else base
    return int(window * pct)

def plan(msg_tokens: list[int], window: int, first=3, last=20, target=0.20):
    total = sum(msg_tokens)
    t = threshold(window)
    if total <= t:
        return f"{total:,} tokens <= threshold {t:,}: no compression"
    middle = msg_tokens[first:len(msg_tokens) - last]
    summary = int(sum(middle) * target)
    after = sum(msg_tokens[:first]) + summary + sum(msg_tokens[-last:])
    return (f"{total:,} tokens > threshold {t:,}: keep first {first} + last {last} messages, "
            f"summarize {len(middle)} middle messages ({sum(middle):,} -> ~{summary:,} tokens); "
            f"after: ~{after:,} ({after / window:.0%} of window)")

@dataclass
class Skill:
    name: str
    created_by: str          # "agent" or "user"
    days_since_use: int
    pinned: bool = False
    state: str = "active"

def curate(skills, stale_after=30, archive_after=90):
    for s in skills:
        if s.created_by != "agent" or s.pinned:
            continue                                  # user skills and pinned skills are never touched
        if s.days_since_use >= archive_after: s.state = "archived (moved to .archive/, recoverable)"
        elif s.days_since_use >= stale_after: s.state = "stale"
    return skills

if __name__ == "__main__":
    print("thresholds:", {w: threshold(w) for w in (128_000, 200_000, 1_000_000)})
    conversation = [2_000, 1_500, 800] + [3_000] * 60 + [1_200] * 20
    for window in (200_000, 1_000_000):
        print(f"window {window:>9,}:", plan(conversation, window))
    print()
    for s in curate([Skill("deploy-staging", "agent", 5), Skill("old-migration-fix", "agent", 45),
                     Skill("2025-report-format", "agent", 120), Skill("pinned-runbook", "agent", 200, pinned=True),
                     Skill("my-writing-style", "user", 300)]):
        print(f"  {s.name:<20} by {s.created_by:<6} unused {s.days_since_use:>3}d -> {s.state}")
