"""Pi's extension-handler composition rules, modelled in Python from
coding-agent/docs/extensions.md ("Handler Composition").

Handlers run in extension load order, then registration order. What a handler's
return value means depends on the event:
  notification   return ignored (observe only)
  mutation       later handlers see in-place changes (e.g. tool_call.input)
  transform      later handlers receive the previous handler's return value
                 (context, tool_result, message_end, input, ...)
  gate           a block/handled result stops the operation's normal path
  last override  the last handler that returns an action wins
Also modelled: MCP tool exposure (codemode | deferred | direct | hidden) with
per-tool overrides where exact names beat patterns and the first pattern wins.
Run: python pi_extensions.py
"""
import fnmatch

class Bus:
    def __init__(self): self.handlers = {}
    def on(self, event, fn): self.handlers.setdefault(event, []).append(fn)

    def tool_call(self, event):                       # mutation + gate
        for h in self.handlers.get("tool_call", []):
            r = h(event)                              # may mutate event["input"]
            if r and r.get("block"):
                return {"blocked": True, "reason": r.get("reason"), "by": h.__name__}
        return {"blocked": False, "input": event["input"]}

    def tool_result(self, result):                    # chained transform
        for h in self.handlers.get("tool_result", []):
            result = h(result) or result
        return result

    def notify(self, event, payload):                 # notification: returns ignored
        for h in self.handlers.get(event, []): h(payload)

# --- three extensions, loaded in this order -------------------------------
def audit(bus, log):
    def audit_calls(e): log.append(f"audit: {e['tool']} {e['input']}")
    bus.on("tool_call", audit_calls)

def profile_wrapper(bus):
    def source_profile(e):
        if e["tool"] == "bash": e["input"]["command"] = "source ~/.profile\n" + e["input"]["command"]
    bus.on("tool_call", source_profile)

def guard(bus):
    def block_rm(e):
        if e["tool"] == "bash" and "rm -rf" in e["input"]["command"]:
            return {"block": True, "reason": "Dangerous command"}
    def redact(r): return {**r, "text": r["text"].replace("AKIA123", "[REDACTED]")}
    def cap(r): return {**r, "text": r["text"][:40] + ("…" if len(r["text"]) > 40 else "")}
    bus.on("tool_call", block_rm); bus.on("tool_result", redact); bus.on("tool_result", cap)

def exposure(tool, server_default, overrides):
    if tool in overrides: return overrides[tool]
    for pattern, value in overrides.items():
        if any(c in pattern for c in "*?") and fnmatch.fnmatch(tool, pattern): return value
    return server_default

if __name__ == "__main__":
    log, bus = [], Bus()
    audit(bus, log); profile_wrapper(bus); guard(bus)
    for cmd in ["pytest -q", "rm -rf build"]:
        r = bus.tool_call({"tool": "bash", "input": {"command": cmd}})
        print(f"{cmd!r:<16} ->", f"BLOCKED by {r['by']}: {r['reason']}" if r["blocked"]
              else "runs as " + repr(r["input"]["command"]))
    print("audit saw (it ran first, before the wrapper mutated the input):"); [print("  ", l) for l in log]
    print("result after transforms:", bus.tool_result({"text": "env shows AKIA123 and a very long tail of output here"})["text"])
    print("\nMCP exposure for server 'github' (default deferred):")
    ov = {"search_code": "direct", "get_*": "codemode", "delete_*": "hidden"}
    for t in ["search_code", "get_issue", "delete_repo", "create_pr"]:
        print(f"   {t:<12} -> {exposure(t, 'deferred', ov)}")
