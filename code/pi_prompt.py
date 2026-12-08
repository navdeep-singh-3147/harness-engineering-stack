"""Pi's system prompt as a replayable log, ported from pi-ai's SystemMessage and
coding-agent/src/core/system-prompt.ts.

  * the prompt is an ordered map of named sections; every section except the
    untagged preamble is wrapped in a tag of its own name
  * a change is NOT an edit of the first message: it is a later system message
    carrying only the changed sections (None removes one) and tools added/removed
  * replaying every system message in order gives the current prompt and tools
  * providers that accept mid-conversation system messages get the update in
    place ("Updated system prompt section ..."), so the cached prefix survives;
    others must rebuild the leading message from the replayed state
Run: python pi_prompt.py
"""
SKILLS_HEADER = ("The following skills provide specialized instructions for specific tasks.\n"
                 "Use the read tool to load a skill's file when the task matches its description.")

def build_sections(cwd, tools, context_files, skills):
    s = {"preamble": "You are a coding assistant running inside pi, a coding agent harness. "
                     "Help users inspect files, run commands, and modify code.",
         "tools": "\n".join(f"- {n}: {snip}" for n, snip in tools) + "\n\nAdditional tools may be available.",
         "rules": "- Use bash for file operations like ls, rg, find\n- Be concise in your responses\n"
                  "- Show file paths clearly when working with files"}
    if context_files:
        s["project_context"] = "Project-specific instructions and guidelines:\n\n" + "\n\n".join(
            f'<project_instructions path="{p}">\n{c}\n</project_instructions>' for p, c in context_files)
    if skills:
        s["skills"] = SKILLS_HEADER + "\n<available_skills>\n" + "\n".join(
            f"  <skill><name>{n}</name><description>{d}</description><location>{l}</location></skill>"
            for n, d, l in skills) + "\n</available_skills>"
    s["cwd"] = cwd
    return {k: (v if k == "preamble" else f"<{k}>\n{v}\n</{k}>") for k, v in s.items()}

def diff(previous, current):
    patch = {k: v for k, v in current.items() if previous.get(k) != v}
    patch.update({k: None for k in previous if k not in current})
    return patch or None

def replay(system_messages):
    state = {}
    for m in system_messages:
        for k, v in m["sections"].items():
            if v is None: state.pop(k, None)
            else: state[k] = v
    return state

def render_update(patch):
    return "\n\n".join(f'Removed system prompt section "{k}".' if v is None
                       else f'Updated system prompt section "{k}":\n\n{v}' for k, v in patch.items())

if __name__ == "__main__":
    tools = [("read", "Read file contents"), ("bash", "Execute bash commands (ls, grep, find, etc.)"),
             ("edit", "Make precise file edits with exact text replacement"), ("write", "Create or overwrite files")]
    agents = [("/repo/AGENTS.md", "Run pytest before finishing.")]
    v1 = build_sections("/repo", tools, agents, [])
    log = [{"role": "system", "sections": v1}]
    print("leading system message sections:", list(v1))
    print(f"leading prompt: {sum(len(x) for x in v1.values())} chars\n")

    # mid-session: the user installs a skill; nothing else changes
    v2 = build_sections("/repo", tools, agents, [("deploy", "Deploy to staging", "/skills/deploy/SKILL.md")])
    patch = diff(replay(log), v2)
    log.append({"role": "system", "sections": patch})
    print("patch appended as a NEW system message, sections:", list(patch))
    print("rendered in place for providers that accept system messages mid-conversation:")
    print("  " + render_update(patch).split("\n")[0])

    # later: the project instructions file is deleted
    v3 = {k: v for k, v in v2.items() if k != "project_context"}
    patch2 = diff(replay(log), v3); log.append({"role": "system", "sections": patch2})
    print("\nsecond patch:", patch2)
    print("replayed state now has:", list(replay(log)))
    print("leading message unchanged (cache prefix intact):", log[0]["sections"] == v1)
