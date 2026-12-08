"""Three pi-ai behaviours, modelled in Python from packages/ai/README.md.

1. Stream reassembly: events for different content blocks may interleave
   (text_delta, toolcall_delta, text_delta ...); consumers must route every
   delta by contentIndex, never assume a block's events are contiguous.
2. Cross-provider handoff: when a transcript is sent to a different model,
   user and tool-result messages pass unchanged, assistant text and tool calls
   are kept, and thinking blocks from another model are DROPPED (signatures and
   encrypted reasoning only work with the model that produced them).
3. System messages: models that accept system messages mid-conversation get
   each later one in place (cache-friendly); others get the replayed prompt
   collapsed into one leading system message.
Run: python pi_ai_model.py
"""
import json

def reassemble(events):
    blocks = {}
    for ev in events:
        i = ev["contentIndex"]
        if ev["type"].endswith("_start"):
            blocks[i] = {"type": ev["type"].split("_")[0], "text": ""}
        elif ev["type"].endswith("_delta"):
            blocks[i]["text"] += ev["delta"]
    return [blocks[i] for i in sorted(blocks)]

def handoff(messages, target):
    out = []
    for m in messages:
        if m["role"] != "assistant":
            out.append(m); continue
        same = (m["provider"], m["model"]) == target
        content = [b for b in m["content"] if same or b["type"] != "thinking"]
        out.append({**m, "content": content})
    return out

def prepare_system(messages, supports_mid_convo):
    if supports_mid_convo:
        return messages
    state, rest = {}, []
    for m in messages:
        if m["role"] == "system":
            for k, v in m["sections"].items():
                if v is None: state.pop(k, None)
                else: state[k] = v
        else:
            rest.append(m)
    return [{"role": "system", "sections": state}] + rest

if __name__ == "__main__":
    events = [{"type": "text_start", "contentIndex": 0}, {"type": "text_delta", "contentIndex": 0, "delta": "Running "},
              {"type": "toolcall_start", "contentIndex": 1}, {"type": "text_delta", "contentIndex": 0, "delta": "the tests."},
              {"type": "toolcall_delta", "contentIndex": 1, "delta": '{"command":'},
              {"type": "toolcall_delta", "contentIndex": 1, "delta": '"pytest -q"}'}]
    print("1. interleaved stream reassembled by contentIndex:")
    for b in reassemble(events): print("   ", b)

    convo = [{"role": "user", "content": "What is 25 * 18?"},
             {"role": "assistant", "provider": "anthropic", "model": "claude-sonnet",
              "content": [{"type": "thinking", "text": "25*18 = 450 (signed)"}, {"type": "text", "text": "450"}]},
             {"role": "user", "content": "Is that correct?"}]
    for target in [("anthropic", "claude-sonnet"), ("openai", "gpt-5-mini")]:
        kept = [b["type"] for b in handoff(convo, target)[1]["content"]]
        print(f"2. sent to {target[1]:<14} assistant blocks kept: {kept}")

    sysmsgs = [{"role": "system", "sections": {"rules": "<rules>Be brief.</rules>", "skills": None}},
               {"role": "user", "content": "hi"},
               {"role": "system", "sections": {"rules": "<rules>Be thorough.</rules>"}},
               {"role": "user", "content": "go on"}]
    for mid in (True, False):
        r = prepare_system(sysmsgs, mid)
        print(f"3. mid-conversation system messages {'supported' if mid else 'unsupported'}: "
              f"{[m['role'] for m in r]}  leading = {json.dumps(r[0]['sections'])}")
