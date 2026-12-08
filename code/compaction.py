"""compaction.py - a cheapest-first context pipeline. Run: python compaction.py"""
import json, hashlib

WINDOW = 200_000
def tokens(x):                       # rough estimate: ~4 characters per token
    return len(json.dumps(x)) // 4

class BlobStore:
    def __init__(self): self.blobs = {}
    def put(self, text):
        ref = "ref://" + hashlib.sha256(text.encode()).hexdigest()[:10]
        self.blobs[ref] = text; return ref

def layer1_budget(msgs, store, cap_tokens=2_000):
    """Oversized tool results -> head + tail + a reference. Nothing is lost."""
    out = []
    for m in msgs:
        if m.get("kind") == "tool_result" and tokens(m["text"]) > cap_tokens:
            ref, keep = store.put(m["text"]), cap_tokens * 2          # chars to keep on each side
            m = {**m, "text": f'{m["text"][:keep]}\n[... truncated, full output at {ref}]\n{m["text"][-keep:]}',
                 "ref": ref}
        out.append(m)
    return out

def layer2_clear_old(msgs, now_step, older_than=12):
    """Old tool results -> one-line stubs. Free, but it changes the prefix from that point."""
    return [{**m, "cleared": True, "text": f'[{m["tool"]} result from step {m["step"]} cleared; {m.get("ref", "re-run to see it")}]'}
            if m.get("kind") == "tool_result" and now_step - m["step"] > older_than and not m.get("cleared")
            else m for m in msgs]

def layer3_summarize(msgs, summarize, keep_tail=6):
    """Keep the task statement and the recent tail; replace the middle with a structured summary."""
    head, middle, tail = msgs[:1], msgs[1:-keep_tail], msgs[-keep_tail:]
    if not middle:
        return msgs, None
    summary = {"kind": "summary", "text": summarize(middle)}
    return head + [summary] + tail, summary

def shape(msgs, store, step, summarize, flush_memory=None, threshold=0.8, window=WINDOW):
    msgs = layer1_budget(msgs, store)
    msgs = layer2_clear_old(msgs, step)
    if tokens(msgs) < threshold * window:
        return msgs, "fits after free layers"
    if flush_memory:
        flush_memory(msgs)                       # OpenClaw-style: save durable facts first
    msgs, s = layer3_summarize(msgs, summarize)
    return msgs, "summarized" if s else "nothing to summarize"

SUMMARY_TEMPLATE = """## Goal\n## Constraints (verbatim)\n## Decisions\n## State (files, passing/failing commands)\n## Open items\n## Handles (ref:// ids)"""

def fake_summarize(middle):
    return SUMMARY_TEMPLATE + f"\n(summarized {len(middle)} messages)"

if __name__ == "__main__":
    store, msgs = BlobStore(), [{"kind": "user", "text": "Fix the flaky auth tests. Never edit vendor/."}]
    for step in range(60):
        msgs.append({"kind": "assistant", "text": "running the next check" * 20, "step": step})
        size = [3_000, 60_000, 20_000][step % 3]               # read, test log, grep
        msgs.append({"kind": "tool_result", "tool": ["read", "pytest", "grep"][step % 3],
                     "text": "x" * size, "step": step})
        before = tokens(msgs)
        msgs, what = shape(msgs, store, step, fake_summarize, window=30_000)   # small window so layer 3 fires
        if step % 10 == 9:
            print(f"step {step + 1:>2}: {before:>7,} -> {tokens(msgs):>7,} tokens ({what})")
    print("blobs stored:", len(store.blobs), "| constraint still present:", "vendor/" in msgs[0]["text"])
