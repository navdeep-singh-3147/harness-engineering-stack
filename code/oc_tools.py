"""OpenCode v2 tool registry, modelled from specs/v2/tools.md and
core/src/plugin/tool-input-repair.ts.

A tool response has up to three values:
  output    schema-validated machine value (what Code Mode scripts receive)
  content   the model-facing value, stored durably
  metadata  small JSON for the UI (dropped, with a warning, if invalid or too big)
The registry, per call: resolve the registration captured for this request ->
repair and decode input -> execute -> encode output -> normalize content ->
bound content (head + tail with an omission marker in the middle; the full text
kept in managed storage) -> run execute.after hooks -> return one outcome.
Input repair fixes only what the schema makes unambiguous ("20" -> 20 for an
integer field, a stringified object -> object) and maps tool names models carry
over from other harnesses ("bash" -> "shell") when no tool has that name.
Run: python oc_tools.py
"""
import json

ALIASES = {"bash": "shell", "Bash": "shell"}
LIMIT = 120                      # tiny, so the demo shows bounding

def repair(inp, schema):
    if isinstance(inp, str):
        try: inp = json.loads(inp)
        except ValueError: return inp
    out = {}
    for k, v in inp.items():
        t = schema.get(k)
        t = t.rstrip("?") if t else t
        if t is None: continue                                     # closed object: drop unknown keys
        if t == "int" and isinstance(v, str) and v.lstrip("-").isdigit(): v = int(v)
        if t == "bool" and v in ("true", "false"): v = v == "true"
        out[k] = v
    return out

def bound(text, store):
    if len(text) <= LIMIT: return text
    store.append(text)                                             # full text retained
    head, tail = text[:LIMIT // 2], text[-LIMIT // 2:]
    return f"{head}\n…{len(text) - LIMIT} chars truncated (full output: managed/{len(store)})…\n{tail}"

class Registry:
    def __init__(self): self.tools, self.store = {}, []
    def register(self, name, schema, execute): self.tools[name] = (schema, execute)
    def call(self, name, raw_input, after=()):
        name = name if name in self.tools else ALIASES.get(name, name)
        if name not in self.tools:
            return {"error": f"Unknown tool {name}"}               # per-call rejection
        schema, execute = self.tools[name]
        inp = repair(raw_input, schema)
        missing = [k for k, t in schema.items() if not t.endswith("?") and k not in inp]
        if missing: return {"error": f"Invalid input: missing {missing}"}   # never executes
        resp = execute(inp)
        outcome = {"tool": name, "input": inp, "content": bound(resp["content"], self.store),
                   "output": resp.get("output"), "metadata": resp.get("metadata")}
        for hook in after: outcome = hook(outcome)
        return outcome

if __name__ == "__main__":
    r = Registry()
    r.register("shell", {"command": "str", "timeout": "int?"},
               lambda i: {"content": "PASSED " * 40, "metadata": {"exit": 0}})
    r.register("read", {"path": "str", "limit": "int?"},
               lambda i: {"content": f"<{i['path']} first {i.get('limit', 2000)} lines>",
                          "output": {"lines": i.get("limit", 2000)}})
    print(r.call("Bash", {"command": "pytest -q", "timeout": "60000", "verbose": True}))
    print(r.call("read", '{"path": "auth.py", "limit": "20"}'))
    print(r.call("read", {"limit": 5}))
    print(r.call("delete_everything", {}))
