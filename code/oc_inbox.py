"""OpenCode v2 prompt admission and execution, modelled from specs/v2/session.md.

  * admission is durable and separate from execution: prompt() records an inbox
    item (idempotent by item id), then sends an advisory wake
  * delivery modes: "steer" (default) delivers at the next safe step boundary,
    in enqueue order; "queue" waits for an idle boundary, one item at a time
  * a control item (compaction, move) is a delivery boundary steers never cross
  * each STEP reloads history and makes one model call; there is no in-memory
    tool loop; promoting new input resets the agent's step allowance
  * a write-ahead execution claim marks a busy period; shutdown or a crash
    leaves it, and startup recovery resumes the claimed session
Run: python oc_inbox.py
"""
class Session:
    def __init__(self, max_steps=3):
        self.inbox, self.history, self.delivered_ids = [], [], set()
        self.claim, self.max_steps, self.steps_left = False, max_steps, max_steps
        self.log = []

    def prompt(self, item_id, text, mode="steer", kind="user"):
        if item_id in self.delivered_ids or any(i["id"] == item_id for i in self.inbox):
            self.log.append(f"admit {item_id}: duplicate id, first admission wins"); return
        self.inbox.append({"id": item_id, "text": text, "mode": mode, "kind": kind})
        self.log.append(f"admit {item_id} ({mode}{', control' if kind != 'user' else ''})")

    def _deliver(self, items):
        for it in items:
            self.inbox.remove(it); self.delivered_ids.add(it["id"])
            if it["kind"] == "user": self.history.append(("user", it["text"]))
            else: self.history.append(("control", it["kind"]))
        if any(i["kind"] == "user" for i in items):
            self.steps_left = self.max_steps        # new input resets the allowance (once per batch)

    def take(self, boundary):
        out = []
        for it in list(self.inbox):
            if it["kind"] != "user":
                if not out: out.append(it)          # a control item delivers alone ...
                break                               # ... and later steers do not cross it
            if it["mode"] == "steer": out.append(it)
            elif boundary == "idle" and not out: out.append(it); break
        return out

    def drain(self, model, crash_at=None):
        self.claim = True; self.log.append("claim written (busy period starts)")
        boundary = "idle"
        while True:
            items = self.take(boundary)
            if items:
                self._deliver(items); self.log.append(f"deliver at {boundary}: {[i['id'] for i in items]}")
            elif boundary == "idle":
                break
            if self.steps_left == 0:
                self.log.append("step allowance spent: final step runs with tools disabled"); break
            self.steps_left -= 1
            reply = model(self.history)                 # one step = one model call on reloaded history
            self.history.append(("assistant", reply))
            self.log.append(f"step -> {reply}")
            if crash_at and len(self.history) >= crash_at:
                self.log.append("process dies; claim is NOT released"); return
            boundary = "step" if reply.startswith("tool:") else "idle"
        self.claim = False; self.log.append("claim released (idle)")

if __name__ == "__main__":
    script = iter(["tool: read auth.py", "tool: edit auth.py", "done", "tool: pytest", "done", "done"])
    s = Session()
    s.prompt("p1", "fix the TTL bug")
    s.prompt("p1", "fix the TTL bug")                   # client retry
    def model(h):
        r = next(script)
        if r == "tool: edit auth.py":                   # user types while the agent works
            s.prompt("p2", "use milliseconds")           # steer (default)
            s.prompt("p3", "then update the README", mode="queue")
        return r
    s.drain(model, crash_at=None)
    print("\n".join(s.log)); print("history:", s.history)
    print("\n-- crash and recovery --")
    s2 = Session(); s2.prompt("a", "long task")
    s2.drain(lambda h: "tool: step", crash_at=3)
    print("\n".join(s2.log[-2:]), "| claim on disk:", s2.claim, "-> startup recovery resumes this session")
