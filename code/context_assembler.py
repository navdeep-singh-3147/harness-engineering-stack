"""context_assembler.py - build a cache-friendly request in volatility order. Run: python context_assembler.py
Produces the keyword arguments for anthropic.Anthropic().messages.create(**request)."""
import json, pathlib, datetime

IDENTITY = "You are a careful coding agent. Read before you edit; verify with tests."
TOOL_GUIDANCE = "Prefer grep and glob to find code. Use edit for small changes, write for new files."
FILE_CAP = 20_000                                   # chars per instruction file (OpenClaw's bootstrap cap)

def instruction_files(cwd: pathlib.Path, home: pathlib.Path):
    """Global first, then from the repo root down to cwd: more specific files load later."""
    found = [home / ".agents" / "AGENTS.md"]
    chain = [p for p in [cwd, *cwd.parents] if (p / ".git").exists() or p == cwd]
    root = chain[-1] if chain else cwd
    path = cwd.relative_to(root).parts if cwd != root else ()
    d = root
    found.append(d / "AGENTS.md")
    for part in path:
        d = d / part; found.append(d / "AGENTS.md")
    return [f for f in found if f.exists()]

def skills_index(skills):
    """One line per skill: name, description, path. Bodies are read on demand."""
    return "Available skills (read the file before using one):\n" + "\n".join(
        f"- {s['name']}: {s['description']} ({s['path']})" for s in sorted(skills, key=lambda s: s["name"]))

def build_request(cwd, home, skills, tools, history, memory_text, tz, model="claude-sonnet-5-5"):
    stable = [IDENTITY, TOOL_GUIDANCE, skills_index(skills)]
    files = [f"<instructions path='{p}'>\n{p.read_text()[:FILE_CAP]}\n</instructions>" for p in instruction_files(cwd, home)]
    system = [{"type": "text", "text": t} for t in stable + files]
    system[-1]["cache_control"] = {"type": "ephemeral"}               # breakpoint after the stable prefix
    system.append({"type": "text", "text": f"Memory snapshot (frozen for this session):\n{memory_text}\nTimezone: {tz}"})
    messages = [dict(m) for m in history]
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    last = messages[-1]
    last["content"] = (last["content"] if isinstance(last["content"], list)
                       else [{"type": "text", "text": last["content"]}]) + [
        {"type": "text", "text": f"<env>cwd={cwd} time={now}</env>"}]  # volatile facts go last
    return {"model": model, "max_tokens": 8_000, "system": system,
            "tools": sorted(tools, key=lambda t: t["name"]), "messages": messages}

if __name__ == "__main__":
    import tempfile
    root = pathlib.Path(tempfile.mkdtemp()); (root / ".git").mkdir()
    (root / "AGENTS.md").write_text("Use pnpm. Run `pnpm test` before finishing.")
    (root / "api").mkdir(); (root / "api" / "AGENTS.md").write_text("API code: never change public route names.")
    home = pathlib.Path(tempfile.mkdtemp())
    req = build_request(root / "api", home,
                        skills=[{"name": "deploy", "description": "ship to staging", "path": "skills/deploy/SKILL.md"}],
                        tools=[{"name": "read", "description": "...", "input_schema": {"type": "object"}},
                               {"name": "bash", "description": "...", "input_schema": {"type": "object"}}],
                        history=[{"role": "user", "content": "Rename the users endpoint handler."}],
                        memory_text="- prefers small diffs", tz="Asia/Kolkata")
    for i, block in enumerate(req["system"]):
        print(i, "CACHE BREAKPOINT" if "cache_control" in block else "", block["text"][:70].replace("\n", " | "))
    print("tools:", [t["name"] for t in req["tools"]])
    print("last message:", json.dumps(req["messages"][-1]["content"])[:160])
