"""Find out WHY a request missed the prompt cache.

Two tools in one file:
  1. prefix_diff(prev, curr): serialize two requests in cache order
     (tools -> system -> messages) and report the first block that differs.
  2. lookback(): model a breakpoint-based cache with a limited backward
     lookback, and show why a long agent turn needs a second breakpoint.
Run: python prefix_diff.py
"""
from __future__ import annotations
import hashlib, json

def blocks(req: dict) -> list[tuple[str, str]]:
    """Flatten a request into (label, canonical_bytes) blocks in cache order."""
    out = []
    for t in req.get("tools", []):
        out.append((f"tool:{t['name']}", json.dumps(t, sort_keys=False)))   # order matters: no sorting here
    for i, s in enumerate(req.get("system", [])):
        out.append((f"system[{i}]", s))
    for i, m in enumerate(req.get("messages", [])):
        out.append((f"msg[{i}]:{m['role']}", json.dumps(m["content"], sort_keys=False)))
    return out

def prefix_diff(prev: dict, curr: dict) -> str:
    a, b = blocks(prev), blocks(curr)
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            j = next(k for k in range(min(len(x[1]), len(y[1])) + 1)
                     if k == min(len(x[1]), len(y[1])) or x[1][k] != y[1][k])
            ctx = lambda s: s[max(0, j - 25): j + 25].replace("\n", "\\n")
            reusable = sum(len(s) for _, s in a[:i])
            return (f"first difference in block {i} ({y[0]}), char {j}\n"
                    f"    before: ...{ctx(x[1])}...\n"
                    f"    after : ...{ctx(y[1])}...\n"
                    f"    reusable prefix: {reusable:,} chars of {sum(len(s) for _, s in b):,}")
    if len(b) >= len(a):
        return f"pure append: {len(b) - len(a)} new block(s); whole previous prompt reusable"
    return "current request is shorter: history was truncated or compacted"

# --- a toy breakpoint cache with limited lookback -------------------------
def h(bs):  # cumulative hash of a prefix
    return hashlib.sha256("".join(s for _, s in bs).encode()).hexdigest()[:12]

class BreakpointCache:
    def __init__(self, lookback=20):
        self.entries, self.lookback = set(), lookback
    def request(self, bs, breakpoints):
        """Read: from each breakpoint walk back up to `lookback` blocks for a hit.
        Write: one entry per breakpoint (the prefix up to it)."""
        hit = 0
        for bp in breakpoints:
            for pos in range(bp, max(-1, bp - self.lookback), -1):
                if h(bs[:pos + 1]) in self.entries:
                    hit = max(hit, pos + 1); break
        for bp in breakpoints:
            self.entries.add(h(bs[:bp + 1]))
        return hit

if __name__ == "__main__":
    tools = [{"name": n, "description": f"{n} tool", "input_schema": {"type": "object"}} for n in ("bash", "edit", "read")]
    base = {"tools": tools,
            "system": ["You are a coding agent. Follow AGENTS.md.", "AGENTS.md: run pytest before finishing."],
            "messages": [{"role": "user", "content": "fix the TTL bug"},
                         {"role": "assistant", "content": [{"type": "tool_use", "name": "bash", "input": {"cmd": "pytest -q"}}]}]}

    print("== 1. appending a tool result ==")
    nxt = json.loads(json.dumps(base)); nxt["messages"].append({"role": "user", "content": [{"type": "tool_result", "content": "1 failed"}]})
    print(prefix_diff(base, nxt))

    print("\n== 2. a timestamp added to the system prompt ==")
    ts = json.loads(json.dumps(nxt)); ts["system"][0] += " Current time: 12:04:31."
    nxt2 = json.loads(json.dumps(ts)); nxt2["system"][0] = nxt2["system"][0].replace("12:04:31", "12:04:58")
    print(prefix_diff(ts, nxt2))

    print("\n== 3. an MCP server re-listed its tools in a different order ==")
    re = json.loads(json.dumps(nxt)); re["tools"] = [tools[1], tools[0], tools[2]]
    print(prefix_diff(nxt, re))

    print("\n== 4. tool input re-serialized with different key order ==")
    ko = json.loads(json.dumps(nxt)); ko["messages"][1]["content"][0]["input"] = {"timeout": 60, "cmd": "pytest -q"}
    k2 = json.loads(json.dumps(nxt)); k2["messages"][1]["content"][0]["input"] = {"cmd": "pytest -q", "timeout": 60}
    print(prefix_diff(ko, k2))

    print("\n== 5. lookback: a step that appends 24 blocks at once ==")
    stable = len(blocks(base)) - 1                 # last block of tools+system+first messages
    for label, bps_fn in (("breakpoint at end only", lambda n: [n - 1]),
                          ("end + stable prefix", lambda n: [n - 1, stable])):
        cache, bs = BreakpointCache(lookback=20), blocks(base)
        cache.request(bs, bps_fn(len(bs)))
        for step in range(12):
            k = 24 if step == 8 else 3              # step 8: 24 tool results land at once
            bs = bs + [(f"s{step}.{j}", f"payload {step}.{j}") for j in range(k)]
            reused = cache.request(bs, bps_fn(len(bs)))
            if step in (7, 8, 9):
                print(f"  {label:<24} step {step}: appended {k:>2} blocks, reused {reused:>2} of {len(bs)}")
