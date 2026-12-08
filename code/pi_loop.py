"""A Python port of the control flow of Pi's runLoop (packages/agent/src/agent-loop.ts).

Same structure as the TypeScript: an OUTER loop that only exists to pick up
follow-up messages queued while the agent was finishing, and an INNER loop
that runs while there are tool calls or steering messages. Plus three details
worth copying:
  * steering messages are injected BEFORE the next model call
  * a response cut off by the token limit ("length") fails all its tool calls
    instead of executing possibly-truncated arguments
  * tools run in parallel by default, results are appended IN CALL ORDER,
    and any tool marked sequential forces the whole batch to run in order
Run: python pi_loop.py
"""
import asyncio

class Queues:
    def __init__(self, steering=None, followups=None):
        self.steering, self.followups = steering or {}, followups or []
    async def get_steering(self, turn):          # Pi: config.getSteeringMessages()
        return self.steering.pop(turn, [])
    async def get_followups(self):               # Pi: config.getFollowUpMessages()
        out, self.followups = self.followups, []
        return out

TOOLS = {
    "read":  {"mode": "parallel",   "delay": 0.03, "run": lambda a: f"<contents of {a}>"},
    "grep":  {"mode": "parallel",   "delay": 0.01, "run": lambda a: f"3 matches for {a}"},
    "edit":  {"mode": "sequential", "delay": 0.01, "run": lambda a: f"edited {a}"},
}

async def run_tool(call, log):
    t = TOOLS[call["name"]]
    log.append(f"    start {call['name']}({call['arg']})")
    await asyncio.sleep(t["delay"])
    log.append(f"    end   {call['name']}({call['arg']})")
    return {"role": "toolResult", "id": call["id"], "content": t["run"](call["arg"])}

async def execute(calls, log):
    if any(TOOLS[c["name"]]["mode"] == "sequential" for c in calls):
        return [await run_tool(c, log) for c in calls]           # executeToolCallsSequential
    return list(await asyncio.gather(*(run_tool(c, log) for c in calls)))  # parallel, ordered

async def run_loop(context, model, q, log):
    pending = await q.get_steering(0)
    turn = 0
    while True:                                   # outer: follow-ups
        more_tools = True
        while more_tools or pending:              # inner: tools and steering
            for m in pending:
                log.append(f"  inject {m['role']}: {m['content']!r}")
                context.append(m)
            pending = []
            msg = model(context)                  # streamAssistantResponse
            context.append(msg); turn += 1
            log.append(f"turn {turn}: model -> stop={msg['stop']} calls={[c['name'] for c in msg['calls']]}")
            more_tools = False
            if msg["calls"]:
                if msg["stop"] == "length":       # failToolCallsFromTruncatedMessage
                    results = [{"role": "toolResult", "id": c["id"], "error": True,
                                "content": "not executed: output hit the token limit; re-issue"} for c in msg["calls"]]
                    log.append("    all calls failed (truncated arguments)")
                else:
                    results = await execute(msg["calls"], log)
                context.extend(results); more_tools = True
            pending = await q.get_steering(turn)
        follow = await q.get_followups()
        if follow:
            log.append("  agent would stop; follow-up queued -> continue")
            pending = follow; continue
        break
    log.append("agent_end")

def scripted_model():
    script = iter([
        {"stop": "toolUse", "calls": [{"id": "1", "name": "read", "arg": "auth.py"}, {"id": "2", "name": "grep", "arg": "ttl"}]},
        {"stop": "length",  "calls": [{"id": "3", "name": "edit", "arg": "auth.py"}]},
        {"stop": "toolUse", "calls": [{"id": "4", "name": "edit", "arg": "auth.py"}, {"id": "5", "name": "read", "arg": "test.py"}]},
        {"stop": "stop",    "calls": []},
        {"stop": "stop",    "calls": []},
    ])
    return lambda ctx: next(script)

if __name__ == "__main__":
    log, ctx = [], [{"role": "user", "content": "fix the TTL bug"}]
    q = Queues(steering={1: [{"role": "user", "content": "use milliseconds"}]},
               followups=[{"role": "user", "content": "now update the README"}])
    asyncio.run(run_loop(ctx, scripted_model(), q, log))
    print("\n".join(log))
    order = [m["id"] for m in ctx if m.get("role") == "toolResult"]
    print("tool results in context, in order:", order)
