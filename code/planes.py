"""Reference architecture as code: six planes behind narrow interfaces.

Each plane is a Protocol. The runtime holds no state between turns: it reads the
event log, asks the execution plane to act, and appends everything it does.
Run: python planes.py
"""
from __future__ import annotations
import json, time, uuid
from dataclasses import dataclass, field
from typing import Protocol, Iterator


# ---- State plane: the only source of truth ---------------------------------
class EventLog(Protocol):
    def append(self, session: str, kind: str, data: dict) -> None: ...
    def read(self, session: str) -> list[dict]: ...

class MemoryLog:
    def __init__(self): self.rows: list[dict] = []
    def append(self, session, kind, data):
        self.rows.append({"s": session, "t": time.time(), "kind": kind, **data})
    def read(self, session):
        return [r for r in self.rows if r["s"] == session]


# ---- Execution plane: the only thing that touches the world -----------------
class Executor(Protocol):
    def run(self, session: str, cmd: str) -> tuple[int, str]: ...

class FakeSandbox:
    def run(self, session, cmd):
        return (0, "3 passed") if "pytest" in cmd else (127, f"{cmd}: not found")


# ---- Policy: decided below the model -----------------------------------------
@dataclass
class Policy:
    allow: tuple = ("pytest*", "ls*", "cat *")
    def decide(self, cmd: str) -> str:
        import fnmatch
        if any(x in cmd for x in ("rm -rf", "curl ", "ssh ")): return "deny"
        return "allow" if any(fnmatch.fnmatch(cmd, p) for p in self.allow) else "ask"


# ---- Model adapter: one interface over providers ----------------------------
class Model(Protocol):
    def stream(self, messages: list[dict]) -> Iterator[dict]: ...

class ScriptedModel:
    """Asks to run the tests once, then answers."""
    def stream(self, messages):
        if not any(m["role"] == "tool" for m in messages):
            yield {"type": "tool_use", "id": "t1", "cmd": "pytest -q"}
        else:
            yield {"type": "text", "text": "Tests pass."}


# ---- Agent runtime: stateless, one call per turn ---------------------------
def history(log: EventLog, session: str) -> list[dict]:
    """The messages array is a view computed from the log."""
    out = []
    for e in log.read(session):
        if e["kind"] == "user": out.append({"role": "user", "content": e["text"]})
        if e["kind"] == "assistant": out.append({"role": "assistant", "content": e["text"]})
        if e["kind"] == "tool_result": out.append({"role": "tool", "content": e["out"]})
    return out

def run_turn(session, text, *, log: EventLog, model: Model, ex: Executor, policy: Policy):
    log.append(session, "user", {"text": text})
    for step in range(10):
        for ev in model.stream(history(log, session)):
            if ev["type"] == "text":
                log.append(session, "assistant", {"text": ev["text"]})
                log.append(session, "turn_end", {"steps": step + 1})
                return ev["text"]
            verdict = policy.decide(ev["cmd"])
            log.append(session, "assistant", {"text": f"[tool_use {ev['cmd']}]"})
            log.append(session, "policy", {"cmd": ev["cmd"], "verdict": verdict})
            code, out = ex.run(session, ev["cmd"]) if verdict == "allow" else (1, f"blocked: {verdict}")
            log.append(session, "tool_result", {"id": ev["id"], "code": code, "out": out})
    log.append(session, "turn_end", {"steps": 10, "reason": "cap"})


# ---- Gateway: one writer per session --------------------------------------
@dataclass
class Gateway:
    log: EventLog
    busy: set = field(default_factory=set)
    def submit(self, session, text, **planes):
        if session in self.busy:
            return "queued"          # a real gateway keeps a per-session queue
        self.busy.add(session)
        try:
            return run_turn(session, text, log=self.log, **planes)
        finally:
            self.busy.discard(session)


if __name__ == "__main__":
    log = MemoryLog()
    gw = Gateway(log)
    sid = "agent:main:cli:" + uuid.uuid4().hex[:6]
    reply = gw.submit(sid, "run the tests", model=ScriptedModel(), ex=FakeSandbox(), policy=Policy())
    print("reply:", reply)
    for e in log.read(sid):
        print(f"  {e['kind']:<12}", json.dumps({k: v for k, v in e.items() if k not in ('s', 't', 'kind')}))
    print("rebuilt history has", len(history(log, sid)), "messages; runtime kept no state")
