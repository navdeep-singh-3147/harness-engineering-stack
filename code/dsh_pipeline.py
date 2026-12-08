"""DeepSeek Harness's tool-execution pipeline, modelled in Python from
docs/tool-execution-pipeline.md.

Order for every call:
  log tool/call -> pre-execute waterfall (hooks, permission, sandbox; may
  allow / deny / ask) -> approval if asked (ABSENT OR UNANSWERABLE = DENY)
  -> monotonic guards (may only deny or abstain) -> execute waterfall
  (timeouts, retries around the body) -> post-execute waterfall (accept,
  block, replace, add context) -> finalize -> log tool/result.
Any throw anywhere becomes an error result rather than crashing the loop.
Run: python dsh_pipeline.py
"""
import time

def waterfall(handlers, value):
    for h in handlers:
        value = h(value)
    return value

class Pipeline:
    def __init__(self, pre, guards, around, post, approval=None):
        self.pre, self.guards, self.around, self.post, self.approval = pre, guards, around, post, approval
        self.log = []

    def call(self, name, args, body):
        self.log.append(("tool/call", name, args))
        try:
            decision = waterfall(self.pre, {"name": name, "args": args, "verdict": "allow"})
            if decision["verdict"] == "ask":
                answer = self.approval(decision) if self.approval else None
                decision["verdict"] = "allow" if answer == "allowed-once" else "deny"   # fail closed
            if decision["verdict"] == "deny":
                result = {"content": f"denied: {decision.get('reason', 'approval unavailable')}", "isError": True}
            else:
                for g in self.guards:                       # monotonic: can only deny
                    if g(decision) == "deny":
                        raise PermissionError(f"guard {g.__name__} denied")
                run = body
                for wrap in self.around: run = wrap(run)
                result = {"content": run(decision["args"]), "isError": False}
            result = waterfall(self.post, result)
        except Exception as e:                              # normalization
            result = {"content": f"error: {e}", "isError": True}
        self.log.append(("tool/result", name, result["content"]))
        return result

# --- example handlers -------------------------------------------------------
def permission(d):
    cmd = d["args"].get("cmd", "")
    if cmd.startswith("rm "): d.update(verdict="deny", reason="rm is not allowed")
    elif cmd.startswith("git push"): d.update(verdict="ask")
    return d

def protect_identity_files(d):          # a guard: abstain unless it must deny
    return "deny" if ".git/hooks" in d["args"].get("path", "") else None

def timeout(seconds):
    def wrap(fn):
        def inner(args):
            t = time.time(); out = fn(args)
            if time.time() - t > seconds: raise TimeoutError("tool exceeded timeout")
            return out
        return inner
    return wrap

def redact_secrets(r):
    r["content"] = r["content"].replace("sk-live-123", "[REDACTED]"); return r

if __name__ == "__main__":
    shell = lambda a: f"ran {a.get('cmd') or 'write ' + a.get('path')}" + (" token=sk-live-123" if "env" in a.get("cmd", "") else "")
    for label, approval in (("no approval service", None), ("human approves once", lambda d: "allowed-once")):
        p = Pipeline([permission], [protect_identity_files], [timeout(5)], [redact_secrets], approval)
        print(f"-- {label}")
        for args in ({"cmd": "pytest -q"}, {"cmd": "printenv"}, {"cmd": "rm -rf /"},
                     {"cmd": "git push origin main"}, {"path": ".git/hooks/pre-commit"}):
            r = p.call("shell", args, shell)
            print(f"   {str(args):<38} -> {r['content']}")
    print("\nlog is append-only and pairs every call with one result:", len(p.log), "events")
