"""OpenCode v2 compaction timing, from packages/core/src/session/compaction.ts.

Constants (with the reasons the source gives):
  RESERVE_SHARE 15%, RESERVE_MIN 16k   free room before compacting; single steps grew
                                       by up to ~22k tokens at p99 in real sessions
  PRECOMPUTE_LEAD 60k                  start a BACKGROUND summary this far before the
                                       ceiling: a summary takes 30-60 s, and the context
                                       can grow 25k+ in that time one time in twenty
  CACHE_LIFETIME 5 min, MARGIN 30 s    only start it while the last response's prompt
                                       cache still has >= 30 s to live, so it reuses it
  PRECOMPUTED_TAIL_SHARE 40%           a held summary is swapped in with at most this
                                       much verbatim tail; a longer tail -> summarize anew
  transcript levels                    whole -> tool outputs clipped (2,000 chars) ->
                                       outputs removed -> user text only -> omitted,
                                       applied to every exchange before any goes further
Run: python oc_compaction.py
"""
RESERVE_SHARE, RESERVE_MIN, PRECOMPUTE_LEAD = 0.15, 16_000, 60_000
CACHE_LIFETIME, CACHE_MARGIN, TAIL_SHARE = 300, 30, 0.40

def ceiling(window): return window - max(int(window * RESERVE_SHARE), RESERVE_MIN)

def decide(tokens, window, secs_since_last_response, held_summary_tail=None):
    c = ceiling(window)
    if tokens >= c:
        if held_summary_tail is not None and held_summary_tail <= TAIL_SHARE * c:
            return f"compact now: swap in the held background summary (tail {held_summary_tail:,} <= {int(TAIL_SHARE * c):,})"
        return "compact now: summarize from scratch on the critical path"
    if tokens >= c - PRECOMPUTE_LEAD:
        if CACHE_LIFETIME - secs_since_last_response >= CACHE_MARGIN:
            return "start a background summary now (cache still warm), keep sending the full history"
        return "near the ceiling, but the cache is about to expire: do not start a background summary"
    return "fits: send the whole conversation unchanged (cache reused)"

LEVELS = ["whole", "tool outputs clipped", "tool outputs removed, inputs clipped", "user text only", "omitted"]
def flatten(exchanges, budget):
    level = [0] * len(exchanges)
    size = lambda: sum(e[l] if l < 4 else 0 for e, l in zip(exchanges, level))
    for lv in range(1, 5):                     # every exchange reaches a level before any goes further
        for i in range(len(exchanges)):        # oldest first
            if size() <= budget: return level, size()
            level[i] = lv
    return level, size()

if __name__ == "__main__":
    for w in (128_000, 200_000, 1_000_000):
        print(f"window {w:>9,}: ceiling {ceiling(w):,}, background summary from {ceiling(w) - PRECOMPUTE_LEAD:,}")
    print()
    for tokens, age, tail in [(90_000, 10, None), (120_000, 40, None), (120_000, 290, None),
                              (171_000, 20, 25_000), (171_000, 20, 90_000)]:
        print(f"{tokens:>7,} tokens, {age:>3}s since reply:", decide(tokens, 200_000, age, tail))
    # each exchange: tokens at [whole, clipped, outputs removed, user only]
    ex = [(30_000, 9_000, 2_500, 300)] * 6
    lv, sz = flatten(ex, 40_000)
    print("\nsummary transcript for 6 exchanges of 30k under a 40k budget:")
    print("  levels:", [LEVELS[l] for l in lv], f"-> {sz:,} tokens")
