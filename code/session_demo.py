"""session_demo.py - crash in the middle of a tool call, then resume from the log. Run: python session_demo.py"""
import json, pathlib, tempfile
from mini_agent import SessionLog

path = pathlib.Path(tempfile.mkdtemp()) / "session.jsonl"
log = SessionLog(path)
log.append("user", text="Run the migration and report.")
log.append("assistant", content=[{"type": "tool_use", "id": "toolu_1", "name": "bash",
                                  "input": {"command": "./migrate.sh"}}])
# --- the process is killed here: the tool call has no result in the log ---

resumed = SessionLog(path)                       # a new process opens the same file
msgs = resumed.messages()
print("events on disk:", resumed.seq)
for m in msgs:
    print(m["role"], "->", json.dumps(m["content"])[:110])
