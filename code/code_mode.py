"""code_mode.py - programmatic tool calling: the model writes a script, tools are an SDK,
every call still passes policy, and only what the script prints returns to the model.
Run: python code_mode.py   (illustration only: run model-written code inside a real sandbox)"""
import contextlib, io, json

ORDERS = [{"customer": c, "status": s} for c, s in
          [("acme", "failed"), ("acme", "failed"), ("acme", "failed"), ("zeta", "ok"), ("zeta", "failed"),
           ("bolt", "failed"), ("bolt", "ok"), ("bolt", "failed")] * 50]        # 400 rows
MANAGERS = {"acme": "asha@example.com", "zeta": "li@example.com", "bolt": "omar@example.com"}
SENT, CALLS = [], []

def policy(name, args):
    if name == "send_email" and not args["to"].endswith("@example.com"):
        raise PermissionError("send_email: external recipients need approval")

class Tools:
    """The generated SDK. Each method is a tool call that goes through the same policy as a direct call."""
    def __getattr__(self, name):
        impl = {"list_orders": lambda: ORDERS,
                "get_customer": lambda customer: {"account_manager": MANAGERS[customer]},
                "send_email": lambda to, subject, body: SENT.append((to, subject)) or "queued"}[name]
        def call(**args):
            policy(name, args); CALLS.append(name); return impl(**args)
        return call

def run_code(script: str) -> str:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        exec(script, {"tools": Tools(), "__builtins__": {"print": print, "len": len, "all": all,
                                                         "sorted": sorted, "set": set, "list": list}})
    return out.getvalue()

MODEL_SCRIPT = '''
orders = tools.list_orders()
last = {}
for o in orders:
    last.setdefault(o["customer"], []).append(o["status"])
failing = sorted(c for c, s in last.items() if all(x == "failed" for x in s[-3:]))
for c in failing:
    mgr = tools.get_customer(customer=c)["account_manager"]
    tools.send_email(to=mgr, subject=c + ": last three orders failed", body="Please follow up.")
print("notified", len(failing), "managers:", failing)
'''

if __name__ == "__main__":
    result = run_code(MODEL_SCRIPT)
    print("returned to the model:", result.strip())
    print("tool calls made:", len(CALLS), "| rows that never entered context:", len(ORDERS))
    print("direct function calling would have put ~", len(json.dumps(ORDERS)) // 4, "tokens of rows into context")
