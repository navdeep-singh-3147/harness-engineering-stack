"""Pi's compaction planning, ported from packages/coding-agent/src/core/compaction/.

  estimate_tokens : chars / 4, rounded up (deliberately conservative)
  should_compact  : context_tokens > context_window - reserve_tokens (16,384)
  find_cut_point  : walk back from the newest entry until keep_recent_tokens
                    (20,000) are kept; cut only at a user or assistant message,
                    never at a tool result; report a "split turn" when the cut
                    lands mid-turn, which gets its own turn-prefix summary
  serialize       : the text sent to the summarizer, tool results cut to 2,000 chars
  file_ops        : read / modified files carried forward across compactions
Run: python pi_compaction.py
"""
import json, math

RESERVE, KEEP_RECENT, TOOL_RESULT_MAX = 16_384, 20_000, 2_000

def estimate_tokens(m):
    if m["role"] == "assistant":
        chars = len(m.get("text", "")) + sum(len(c["name"]) + len(json.dumps(c["args"])) for c in m.get("calls", []))
    else:
        chars = len(m.get("text", ""))
    return math.ceil(chars / 4)

def should_compact(context_tokens, window, reserve=RESERVE):
    return context_tokens > window - reserve

def valid_cut_points(entries):
    return [i for i, e in enumerate(entries) if e["role"] in ("user", "assistant")]

def find_cut_point(entries, keep=KEEP_RECENT):
    cuts = valid_cut_points(entries)
    acc, cut = 0, cuts[0]
    for i in range(len(entries) - 1, -1, -1):
        acc += estimate_tokens(entries[i])
        if acc >= keep:
            cut = next((c for c in cuts if c >= i), cuts[-1])
            break
    turn_start = next((j for j in range(cut, -1, -1) if entries[j]["role"] == "user"), -1)
    split = entries[cut]["role"] != "user"
    return cut, (turn_start if split else -1), split

def serialize(msgs):
    out = []
    for m in msgs:
        if m["role"] == "user": out.append(f"[User]: {m['text']}")
        elif m["role"] == "assistant":
            if m.get("text"): out.append(f"[Assistant]: {m['text']}")
            if m.get("calls"):
                out.append("[Assistant tool calls]: " + "; ".join(
                    f"{c['name']}(" + ", ".join(f"{k}={json.dumps(v)}" for k, v in c["args"].items()) + ")" for c in m["calls"]))
        else:
            t = m["text"]
            if len(t) > TOOL_RESULT_MAX:
                t = t[:TOOL_RESULT_MAX] + f"\n\n[... {len(m['text']) - TOOL_RESULT_MAX} more characters truncated]"
            out.append(f"[Tool result]: {t}")
    return "\n\n".join(out)

def file_ops(msgs, previous=None):
    ops = {"read": set((previous or {}).get("readFiles", [])), "modified": set((previous or {}).get("modifiedFiles", []))}
    for m in msgs:
        for c in m.get("calls", []):
            if c["name"] == "read": ops["read"].add(c["args"]["path"])
            if c["name"] in ("edit", "write"): ops["modified"].add(c["args"]["path"])
    return {"readFiles": sorted(ops["read"]), "modifiedFiles": sorted(ops["modified"])}

if __name__ == "__main__":
    # a session: 3 turns; turn 3 is a long tool-heavy turn
    s = [{"role": "user", "text": "Fix the TTL bug in auth/token.py. Never edit tests/."},
         {"role": "assistant", "calls": [{"name": "read", "args": {"path": "auth/token.py"}}]},
         {"role": "toolResult", "text": "x" * 24_000},
         {"role": "assistant", "calls": [{"name": "edit", "args": {"path": "auth/token.py", "edits": "..."}}]},
         {"role": "toolResult", "text": "ok"},
         {"role": "user", "text": "Now run the full test suite and fix whatever fails."}]
    for k in range(6):
        s += [{"role": "assistant", "calls": [{"name": "bash", "args": {"command": f"pytest tests/part{k}"}}]},
              {"role": "toolResult", "text": "F" * 14_000}]
    total = sum(estimate_tokens(m) for m in s)
    print(f"entries {len(s)}, estimated context {total:,} tokens")
    for window in (128_000, 32_000):
        print(f"  window {window:>7,}: compact? {should_compact(total, window)} (threshold {window - RESERVE:,})")
    cut, turn_start, split = find_cut_point(s)
    kept = sum(estimate_tokens(m) for m in s[cut:])
    print(f"cut at entry {cut} ({s[cut]['role']}), keeping {kept:,} tokens; split turn: {split}"
          + (f", turn started at entry {turn_start}" if split else ""))
    print("  history summary covers entries", f"0..{turn_start - 1 if split else cut - 1}",
          "| turn-prefix summary covers", f"{turn_start}..{cut - 1}" if split else "nothing")
    text = serialize(s[:turn_start if split else cut])
    print(f"serialized for the summarizer: {len(text):,} chars (raw {sum(len(m.get('text','')) for m in s[:cut]):,})")
    print("file ops carried forward:", file_ops(s[:cut], previous={"readFiles": ["README.md"]}))
