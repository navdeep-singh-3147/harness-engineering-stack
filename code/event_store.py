"""A production-shaped session store in ~150 lines of standard library.

  * SQLite in WAL mode, one append-only `events` table
  * session keys that encode scope (agent:channel:kind:peer)
  * fork = new branch whose parent pointer is an earlier event
  * read-time projection: compaction markers hide old events without deleting them
  * writer claims: only the run holding the claim may append
  * idempotency keys: a retried side effect is recorded once
  * lanes: one run per session at a time, a global cap across sessions
Run: python event_store.py
"""
from __future__ import annotations
import asyncio, json, sqlite3, tempfile, time, uuid, pathlib

SCHEMA = """
CREATE TABLE IF NOT EXISTS events(
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  session TEXT NOT NULL, branch TEXT NOT NULL, parent_seq INTEGER,
  type TEXT NOT NULL, body TEXT NOT NULL, writer TEXT, idem TEXT, ts REAL NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS idem_once ON events(session, idem) WHERE idem IS NOT NULL;
CREATE TABLE IF NOT EXISTS claims(session TEXT PRIMARY KEY, writer TEXT, expires REAL);
"""

def session_key(agent: str, channel: str, kind: str, peer: str, scope="per-channel-peer") -> str:
    """Scope decides who shares a conversation. 'main' collapses all DMs into one session."""
    if scope == "main" and kind == "dm":
        return f"agent:{agent}:main"
    return f"agent:{agent}:{channel}:{kind}:{peer}"

class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL"); self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript(SCHEMA)

    # ---- writer claims -------------------------------------------------
    def claim(self, session, writer, ttl=30.0) -> bool:
        now = time.time()
        with self.db:  # one transaction
            row = self.db.execute("SELECT writer, expires FROM claims WHERE session=?", (session,)).fetchone()
            if row and row[0] != writer and row[1] > now:
                return False
            self.db.execute("INSERT OR REPLACE INTO claims VALUES(?,?,?)", (session, writer, now + ttl))
        return True

    def release(self, session, writer):
        self.db.execute("DELETE FROM claims WHERE session=? AND writer=?", (session, writer))

    # ---- append ---------------------------------------------------------
    def append(self, session, type_, body, *, writer, branch="main", idem=None) -> int | None:
        row = self.db.execute("SELECT writer, expires FROM claims WHERE session=?", (session,)).fetchone()
        if not row or row[0] != writer or row[1] < time.time():
            raise PermissionError(f"{writer} does not hold the claim on {session}")
        head = self.db.execute("SELECT max(seq) FROM events WHERE session=? AND branch=?", (session, branch)).fetchone()[0]
        try:
            cur = self.db.execute(
                "INSERT INTO events(session,branch,parent_seq,type,body,writer,idem,ts) VALUES(?,?,?,?,?,?,?,?)",
                (session, branch, head, type_, json.dumps(body), writer, idem, time.time()))
            return cur.lastrowid
        except sqlite3.IntegrityError:
            return None   # idempotency key already recorded: the side effect happened once

    # ---- fork -------------------------------------------------------------
    def fork(self, session, at_seq, writer) -> str:
        n = self.db.execute("SELECT count(DISTINCT branch) FROM events WHERE session=?", (session,)).fetchone()[0]
        branch = f"fork{n}"
        self.db.execute("INSERT INTO events(session,branch,parent_seq,type,body,writer,ts) VALUES(?,?,?,?,?,?,?)",
                        (session, branch, at_seq, "fork", json.dumps({"from": at_seq}), writer, time.time()))
        return branch

    # ---- read: walk parent pointers, then project ----------------------------
    def chain(self, session, branch="main") -> list[dict]:
        rows = {r[0]: r for r in self.db.execute(
            "SELECT seq,branch,parent_seq,type,body FROM events WHERE session=?", (session,))}
        head = max((s for s, r in rows.items() if r[1] == branch), default=None)
        out = []
        while head is not None:
            seq, br, parent, t, body = rows[head]
            out.append({"seq": seq, "type": t, **json.loads(body)})
            head = parent
        return out[::-1]

    def messages(self, session, branch="main") -> list[dict]:
        """Read-time projection. A compaction event replaces everything before its
        'upto' seq with its summary -- in the VIEW only; the rows are still on disk."""
        ev = self.chain(session, branch)
        last_c = max((e for e in ev if e["type"] == "compaction"), key=lambda e: e["seq"], default=None)
        msgs = []
        if last_c:
            msgs.append({"role": "user", "content": "[summary] " + last_c["summary"]})
            ev = [e for e in ev if e["seq"] > last_c["upto"] and e["type"] != "compaction"]
        open_calls = {}
        for e in ev:
            if e["type"] == "user": msgs.append({"role": "user", "content": e["text"]})
            elif e["type"] == "tool_use":
                msgs.append({"role": "assistant", "content": f"[tool_use {e['id']} {e['cmd']}]"}); open_calls[e["id"]] = True
            elif e["type"] == "tool_result":
                msgs.append({"role": "user", "content": f"[tool_result {e['id']}] {e['out']}"}); open_calls.pop(e["id"], None)
            elif e["type"] == "assistant": msgs.append({"role": "assistant", "content": e["text"]})
        for cid in open_calls:   # repair dangling calls so the history is valid
            msgs.append({"role": "user", "content": f"[tool_result {cid}] interrupted (outcome unknown)"})
        return msgs

# ---- lanes: per-session serial, global cap ------------------------------------
class Lanes:
    def __init__(self, global_cap=4):
        self.global_ = asyncio.Semaphore(global_cap); self.per = {}
    async def run(self, key, coro_fn):
        lock = self.per.setdefault(key, asyncio.Lock())
        async with lock, self.global_:
            return await coro_fn()

async def lane_demo():
    lanes, log = Lanes(global_cap=2), []
    async def job(key, n):
        log.append(f"start {key[-5:]}#{n}"); await asyncio.sleep(0.01); log.append(f"end   {key[-5:]}#{n}")
    a, b, c = (session_key("main", "whatsapp", "dm", p) for p in ("+9101", "+9102", "+9103"))
    await asyncio.gather(lanes.run(a, lambda: job(a, 1)), lanes.run(a, lambda: job(a, 2)),
                         lanes.run(b, lambda: job(b, 1)), lanes.run(c, lambda: job(c, 1)))
    return log

if __name__ == "__main__":
    st = Store(pathlib.Path(tempfile.mkdtemp()) / "sessions.db")
    s = session_key("main", "whatsapp", "dm", "+919800000000")
    print("session key:", s, "| with scope=main:", session_key("main", "whatsapp", "dm", "+91...", scope="main"))

    print("\n== writer claims ==")
    print("run_A claims:", st.claim(s, "run_A"), "| run_B claims while A holds it:", st.claim(s, "run_B"))
    try: st.append(s, "user", {"text": "hi"}, writer="run_B")
    except PermissionError as e: print("run_B append refused:", e)

    print("\n== a turn, with a retried side effect ==")
    st.append(s, "user", {"text": "deploy staging and tell me when done"}, writer="run_A")
    st.append(s, "tool_use", {"id": "t1", "cmd": "deploy staging"}, writer="run_A")
    st.append(s, "tool_result", {"id": "t1", "out": "deployed v42"}, writer="run_A")
    first = st.append(s, "side_effect", {"send": "Staging is on v42"}, writer="run_A", idem="notify-t1")
    retry = st.append(s, "side_effect", {"send": "Staging is on v42"}, writer="run_A", idem="notify-t1")
    print("notification recorded at seq", first, "| retry recorded:", retry)
    fork_point = st.append(s, "assistant", {"text": "Staging is on v42."}, writer="run_A")

    print("\n== compaction is a marker, not a rewrite ==")
    st.append(s, "user", {"text": "now run the smoke tests"}, writer="run_A")
    st.append(s, "compaction", {"upto": fork_point, "summary": "Deployed staging v42; user notified."}, writer="run_A")
    st.append(s, "tool_use", {"id": "t2", "cmd": "pytest smoke/"}, writer="run_A")
    rows = st.db.execute("SELECT count(*) FROM events WHERE session=?", (s,)).fetchone()[0]
    print(f"rows on disk: {rows} | messages the model sees:")
    for m in st.messages(s): print("  ", m["role"], "->", m["content"])

    print("\n== fork from before the smoke tests ==")
    br = st.fork(s, fork_point, writer="run_A")
    st.append(s, "user", {"text": "roll back instead"}, writer="run_A", branch=br)
    print(f"branch {br}:", [m["content"][:28] for m in st.messages(s, br)])
    st.release(s, "run_A")

    print("\n== lanes: same session serial, others parallel, global cap 2 ==")
    for line in asyncio.run(lane_demo()): print("  ", line)
