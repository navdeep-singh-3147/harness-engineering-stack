"""Pi's session tree, ported from coding-agent/src/core/session-manager.ts.

  * one JSONL file; line 1 is a header; every entry has id and parentId
  * a LEAF pointer marks where the next entry attaches; branch(id) moves it,
    so branching never rewrites or deletes anything
  * the context sent to the model is the path root -> leaf, with:
      - the latest compaction entry replacing everything before firstKeptEntryId
      - context_edit entries replacing or hiding a target entry
      - labels, custom entries etc. ignored
  * the file is created lazily, only once a user or assistant message exists,
    with exclusive create; later entries are appended one line each
  * if a write fails, the in-memory entry is rolled back so no later entry
    can point at a parent that is missing from the file
Run: python pi_sessions.py
"""
import json, os, tempfile, itertools

class Session:
    def __init__(self, path, cwd="/repo"):
        self.path, self.entries, self.by_id, self.leaf, self.flushed = path, [], {}, None, False
        self.header = {"type": "session", "version": 3, "id": "s1", "cwd": cwd}
        self._ids = (f"e{n}" for n in itertools.count(1))
        self.fail_next_write = False

    def _persist(self, e):
        if self.fail_next_write:
            self.fail_next_write = False; raise OSError("disk full")
        if not self.flushed:
            if not any(x["type"] == "message" and x["role"] in ("user", "assistant") for x in self.entries):
                return                                     # setup-only sessions leave no file
            with open(self.path, "x") as f:                # exclusive create, like "wx"
                for x in [self.header, *self.entries]: f.write(json.dumps(x) + "\n")
            self.flushed = True
        else:
            with open(self.path, "a") as f: f.write(json.dumps(e) + "\n")

    def append(self, type_, **fields):
        e = {"type": type_, "id": next(self._ids), "parentId": self.leaf, **fields}
        prev = self.leaf
        self.entries.append(e); self.by_id[e["id"]] = e; self.leaf = e["id"]
        try:
            self._persist(e)
        except OSError:
            self.entries.pop(); del self.by_id[e["id"]]; self.leaf = prev   # roll back
            raise
        return e["id"]

    def branch(self, from_id):  self.leaf = from_id
    def branch_with_summary(self, from_id, summary):
        frm = self.leaf; self.leaf = from_id
        return self.append("branch_summary", fromId=frm, summary=summary)

    def path_to_leaf(self, leaf=None):
        out, cur = [], self.by_id.get(leaf or self.leaf)
        while cur: out.append(cur); cur = self.by_id.get(cur["parentId"])
        return out[::-1]

    def context(self):
        path = self.path_to_leaf()
        comp = next((e for e in reversed(path) if e["type"] == "compaction"), None)
        if comp:
            keep_from = next(i for i, e in enumerate(path) if e["id"] == comp["firstKeptEntryId"])
            path = [comp] + [e for e in path[keep_from:] if e is not comp]
        edits = {e["targetId"]: e["replacement"] for e in path if e["type"] == "context_edit"}
        msgs = []
        for e in path:
            if e["type"] == "compaction": msgs.append(f"[summary] {e['summary']}")
            elif e["type"] == "branch_summary": msgs.append(f"[left branch] {e['summary']}")
            elif e["type"] == "message":
                if e["id"] in edits and edits[e["id"]] is None: continue
                text = edits.get(e["id"]) or e["text"]
                msgs.append(f"{e['role']}: {text}")
        return msgs

if __name__ == "__main__":
    d = tempfile.mkdtemp(); p = os.path.join(d, "2026-12-08_s1.jsonl")
    s = Session(p)
    s.append("model_change", provider="anthropic", modelId="claude-opus")
    print("after a setup entry, file exists:", os.path.exists(p))
    a = s.append("message", role="user", text="Fix the TTL bug")
    print("after the first user message, file exists:", os.path.exists(p))
    b = s.append("message", role="assistant", text="Plan A: patch token.py")
    c = s.append("message", role="toolResult", text="40,000 chars of test output")
    s.append("context_edit", targetId=c, replacement="[test output trimmed: 2 failed]")
    s.append("message", role="assistant", text="Plan A failed")
    print("\nmain branch context:"); [print("  ", m) for m in s.context()]

    s.branch_with_summary(b, "Tried plan A; tests failed on session TTL")
    s.append("message", role="user", text="Try plan B: fix the cache instead")
    print("\nnew branch context (forked after entry", b + "):"); [print("  ", m) for m in s.context()]

    s.fail_next_write = True
    try: s.append("message", role="assistant", text="lost")
    except OSError as e: print("\nwrite failed:", e, "| leaf rolled back to", s.leaf)
    lines = open(p).read().splitlines()
    print(f"file: {len(lines)} lines, every entry's parent present:",
          all(json.loads(l).get("parentId") in {None, *[json.loads(x)['id'] for x in lines[1:]]} for l in lines[1:]))
