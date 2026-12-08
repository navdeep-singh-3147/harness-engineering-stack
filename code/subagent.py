"""subagent.py - delegate a task to a child loop with its own context, restricted tools,
a sidechain log and a structured hand-back. Builds on mini_agent.py. Run: python subagent.py"""
import json, pathlib, tempfile
import mini_agent as ma

HANDBACK = ('End with ONLY a JSON object: {"status": "done|blocked|failed", "summary": "...", '
            '"evidence": [{"path": "...", "note": "..."}], "open_questions": []}')

def spawn(task, model, parent_log_path, allowed=("read", "bash"), depth=0):
    if depth >= 1:
        return {"status": "failed", "summary": "subagents cannot spawn subagents"}
    saved = dict(ma.TOOLS)
    ma.TOOLS = {k: v for k, v in saved.items() if k in allowed}          # restricted tool set
    side = pathlib.Path(parent_log_path).with_suffix(f".sub{abs(hash(task)) % 10_000}.jsonl")
    try:
        text = ma.run_turn(model, ma.SessionLog(side), f"{task}\n\n{HANDBACK}")   # fresh context
    finally:
        ma.TOOLS = saved
    try:
        result = json.loads(text[text.index("{"):])
    except ValueError:
        result = {"status": "failed", "summary": "child returned no valid JSON"}
    result["transcript"] = str(side)                                       # kept for humans and evals
    return result

if __name__ == "__main__":
    ma.WORKSPACE = pathlib.Path(tempfile.mkdtemp())
    (ma.WORKSPACE / "pay.py").write_text("def charge(c):\n    return http.post('/charge', c)  # no retry\n")
    (ma.WORKSPACE / "refund.py").write_text("def refund(r):\n    return retry(http.post, '/refund', r)\n")
    child = ma.FakeModel([
        {"tools": [("bash", {"command": "grep -n 'http.post' *.py"})]},
        {"tools": [("read", {"path": "pay.py"})]},
        {"say": json.dumps({"status": "done", "summary": "1 of 2 payment calls lacks a retry.",
                            "evidence": [{"path": "pay.py", "note": "charge() posts without retry"}],
                            "open_questions": ["Is /charge idempotent?"]})}])
    out = spawn("Find payment API calls without retries.", child, ma.WORKSPACE / "parent.jsonl")
    print(json.dumps({k: v for k, v in out.items() if k != "transcript"}, indent=1))
    print("child log lines:", sum(1 for _ in open(out["transcript"])), "| parent receives", len(json.dumps(out)), "chars")
