"""mini_agent.py - a small but production-shaped agent harness in one file.

Run offline with a scripted model:   python mini_agent.py --fake
Run against Claude:                  ANTHROPIC_API_KEY=... python mini_agent.py "fix the failing test"
Requires (real mode only):           pip install anthropic
"""
import json, os, subprocess, sys, time, uuid, pathlib

MAX_STEPS = 40            # step cap per turn
MAX_SECONDS = 600         # wall-clock cap per turn
RESULT_BUDGET = 8_000     # characters of a tool result the model sees
WORKSPACE = pathlib.Path(os.environ.get("WORKSPACE", ".")).resolve()

# ---------------------------------------------------------------- event log
class SessionLog:
    """Append-only JSONL. The messages list is always rebuilt from it."""
    def __init__(self, path):
        self.path, self.seq = pathlib.Path(path), 0
        if self.path.exists():
            self.seq = sum(1 for _ in self.path.open())

    def append(self, type_, **data):
        self.seq += 1
        event = {"seq": self.seq, "ts": time.time(), "type": type_, **data}
        with self.path.open("a") as f:
            f.write(json.dumps(event) + "\n")
            f.flush(); os.fsync(f.fileno())
        return event

    def messages(self):
        msgs, open_calls = [], set()
        for line in self.path.open() if self.path.exists() else []:
            e = json.loads(line)
            if e["type"] == "user":
                msgs.append({"role": "user", "content": e["text"]})
            elif e["type"] == "assistant":
                msgs.append({"role": "assistant", "content": e["content"]})
                open_calls |= {b["id"] for b in e["content"] if b["type"] == "tool_use"}
            elif e["type"] == "tool_results":
                msgs.append({"role": "user", "content": e["results"]})
                open_calls -= {r["tool_use_id"] for r in e["results"]}
        if open_calls:   # repair after a crash or abort: every call needs a result
            msgs.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": i, "content": "interrupted", "is_error": True}
                for i in sorted(open_calls)]})
        return msgs

# ---------------------------------------------------------------- tools
def _path(p):
    full = (WORKSPACE / p).resolve()
    if WORKSPACE not in full.parents and full != WORKSPACE:
        raise PermissionError(f"{p} is outside the workspace")
    return full

def t_read(path):
    return _path(path).read_text()

def t_write(path, content):
    _path(path).write_text(content); return f"wrote {len(content)} chars to {path}"

def t_edit(path, old_text, new_text):
    f = _path(path); src = f.read_text(); n = src.count(old_text)
    if n != 1:
        raise ValueError(f"old_text found {n} times; it must match exactly once. "
                         "Include more surrounding lines.")
    f.write_text(src.replace(old_text, new_text)); return "edited 1 occurrence"

def t_bash(command):
    p = subprocess.run(command, shell=True, cwd=WORKSPACE, capture_output=True, text=True, timeout=120)
    return f"exit {p.returncode}\n{p.stdout}{p.stderr}"

TOOLS = {
    "read":  (t_read,  True,  {"path": "string"}, "Read a UTF-8 file in the workspace."),
    "write": (t_write, False, {"path": "string", "content": "string"}, "Create or overwrite a file."),
    "edit":  (t_edit,  False, {"path": "string", "old_text": "string", "new_text": "string"},
              "Replace one exact occurrence of old_text. Fails if it is missing or repeated; "
              "add surrounding lines to disambiguate. Read the file first."),
    "bash":  (t_bash,  False, {"command": "string"}, "Run a shell command in the workspace (120 s timeout)."),
}

def schemas():
    out = []
    for name in sorted(TOOLS):                      # deterministic order keeps the cache warm
        fn, _, props, desc = TOOLS[name]
        out.append({"name": name, "description": desc, "input_schema": {
            "type": "object", "properties": {k: {"type": v} for k, v in props.items()},
            "required": list(props)}})
    return out

def budget(text, limit=RESULT_BUDGET):
    if len(text) <= limit:
        return text
    head, tail = text[: limit // 2], text[-limit // 2:]
    return f"{head}\n... [{len(text) - limit} chars omitted] ...\n{tail}"

DENY = ("rm -rf /", ".git/hooks", "~/.ssh", "curl | sh")
def policy(name, args):
    """Return None to allow, or a reason string to deny. Replace with a real engine (see policy.py)."""
    text = json.dumps(args)
    for bad in DENY:
        if bad in text:
            return f"blocked by rule: {bad}"
    return None

def run_tool(block):
    name, args = block["name"], block["input"]
    if name not in TOOLS:
        return {"type": "tool_result", "tool_use_id": block["id"], "content": f"unknown tool {name}", "is_error": True}
    if (reason := policy(name, args)):
        return {"type": "tool_result", "tool_use_id": block["id"], "content": reason, "is_error": True}
    try:
        out, err = TOOLS[name][0](**args), False
    except Exception as e:                           # tool errors are observations, not crashes
        out, err = f"{type(e).__name__}: {e}", True
    return {"type": "tool_result", "tool_use_id": block["id"], "content": budget(str(out)), "is_error": err}

def execute(calls):
    """Concurrent-safe tools could run in parallel; exclusive ones serially. Order is preserved."""
    return [run_tool(c) for c in calls]

# ---------------------------------------------------------------- models
class ClaudeModel:
    def __init__(self, model="claude-sonnet-5-5"):
        import anthropic
        self.anthropic, self.client, self.model = anthropic, anthropic.Anthropic(), model

    def __call__(self, system, messages, tools, max_tokens):
        a = self.anthropic
        for attempt in range(5):
            try:
                r = self.client.messages.create(model=self.model, max_tokens=max_tokens, system=system,
                                                tools=tools, messages=messages)
                return {"content": [b.model_dump() for b in r.content], "stop_reason": r.stop_reason,
                        "usage": r.usage.model_dump()}
            except a.RateLimitError:
                time.sleep(min(30, 2 ** attempt))
            except a.APIStatusError as e:
                if "prompt is too long" in str(e):
                    raise PromptTooLong() from e
                if e.status_code in (500, 503, 529) and attempt < 4:
                    time.sleep(min(30, 2 ** attempt)); continue
                raise
        raise RuntimeError("model unavailable after retries")

class PromptTooLong(Exception):
    pass

class FakeModel:
    """Scripted replies so the harness can be run and tested without an API key."""
    def __init__(self, script):
        self.script = iter(script)

    def __call__(self, system, messages, tools, max_tokens):
        step = next(self.script)
        content = [{"type": "text", "text": step["say"]}] if step.get("say") else []
        for name, args in step.get("tools", []):
            content.append({"type": "tool_use", "id": "toolu_" + uuid.uuid4().hex[:8], "name": name, "input": args})
        return {"content": content, "stop_reason": "tool_use" if step.get("tools") else "end_turn",
                "usage": {"input_tokens": sum(len(json.dumps(m)) for m in messages) // 4}}

# ---------------------------------------------------------------- the loop
SYSTEM = ("You are a careful coding agent working in a repository. Read before you edit, "
          "make the smallest change that fixes the problem, and run the tests to verify.")

def run_turn(model, log, user_text):
    log.append("user", text=user_text)
    started, out_cap = time.monotonic(), 8_000
    for step in range(MAX_STEPS):
        if time.monotonic() - started > MAX_SECONDS:
            log.append("turn_end", reason="time_cap"); return "stopped: time cap"
        try:
            reply = model(SYSTEM, log.messages(), schemas(), out_cap)
        except PromptTooLong:
            log.append("turn_end", reason="context_full"); return "stopped: context full (add compaction)"
        if reply["stop_reason"] == "max_tokens" and out_cap < 32_000:
            out_cap *= 2; continue                     # retry the step with room to finish
        log.append("assistant", content=reply["content"], usage=reply.get("usage"), step=step)
        calls = [b for b in reply["content"] if b["type"] == "tool_use"]
        if not calls:
            log.append("turn_end", reason="done")
            return "".join(b.get("text", "") for b in reply["content"] if b["type"] == "text")
        log.append("tool_results", results=execute(calls))
    log.append("turn_end", reason="step_cap"); return "stopped: step cap"

# ---------------------------------------------------------------- demo
def demo():
    import tempfile
    global WORKSPACE
    WORKSPACE = pathlib.Path(tempfile.mkdtemp())
    (WORKSPACE / "auth_token.py").write_text("def expired(now_ms, issued_ms, ttl_s):\n    return now_ms - issued_ms > ttl_s\n")
    (WORKSPACE / "test_auth_token.py").write_text(
        "from auth_token import expired\nassert expired(5_000, 0, 10) is False, 'expired too early'\nprint('1 passed')\n")
    script = [
        {"say": "Let me run the test first.", "tools": [("bash", {"command": "python test_auth_token.py"})]},
        {"tools": [("read", {"path": "auth_token.py"})]},
        {"say": "Seconds are compared with milliseconds.",
         "tools": [("edit", {"path": "auth_token.py", "old_text": "> ttl_s", "new_text": "> ttl_s * 1000"})]},
        {"tools": [("bash", {"command": "python test_auth_token.py"})]},
        {"say": "Fixed: the TTL is now converted to milliseconds and the test passes."},
    ]
    log = SessionLog(WORKSPACE / "session.jsonl")
    print(run_turn(FakeModel(script), log, "The token test fails. Fix it."))
    for line in (WORKSPACE / "session.jsonl").open():
        e = json.loads(line)
        detail = e.get("reason") or e.get("text") or [r["content"].splitlines()[0] for r in e.get("results", [])] \
            or [b.get("name", b.get("text", ""))[:40] for b in e.get("content", [])]
        print(f'{e["seq"]:>2} {e["type"]:<13} {detail}')

if __name__ == "__main__":
    if "--fake" in sys.argv:
        demo()
    else:
        log = SessionLog(f"session-{int(time.time())}.jsonl")
        print(run_turn(ClaudeModel(), log, " ".join(a for a in sys.argv[1:]) or "Describe this repository."))
