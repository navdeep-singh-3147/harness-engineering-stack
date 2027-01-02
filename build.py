import html, re, pathlib, json
root = pathlib.Path(__file__).parent
code = root / "code"
out = root / "pages"; out.mkdir(exist_ok=True)
heads = {}
for src in sorted((root / "src").glob("*.html")):
    s = src.read_text()
    def sub(m):
        name = m.group(1)
        return f'<pre data-lang="python" data-file="{name}"><code>{html.escape((code / name).read_text())}</code></pre>'
    s = re.sub(r"\{\{code:([\w.]+)\}\}", sub, s)
    # citation sanity
    i = s.find('<ol class="refs">')
    n = len(re.findall(r"<li>", s[i:])) if i >= 0 else 0
    bad = [r for r in re.findall(r'data-r="(\d+)"', s) if int(r) > n]
    if bad: print("BAD CITE", src.name, bad, n)
    (out / src.name).write_text(s)
    heads[src.stem] = [html.unescape(re.sub(r"<[^>]+>", "", h)).strip() for h in re.findall(r"<h[23][^>]*>(.*?)</h[23]>", s, re.S)]
(out / "heads.json").write_text(json.dumps(heads, ensure_ascii=False))
print(len(list(out.glob("*.html"))), "pages")

srcd = out
# appended to build.py: writes pages/search.json (pages, sections, glossary terms)
import unicodedata
STOP = set("""a about above after again against all also an and any are as at be because been before being below between both but by can could did do does doing down during each few for from further had has have having he her here hers him his how i if in into is it its itself just me more most my no nor not now of off on once only or other our ours out over own same she should so some such than that the their them then there these they this those through to too under until up very was we were what when where which while who whom why will with would you your yours one two also via per like used uses using use get gets make makes made may might must much many every each""".split())
def _norm(s):
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()
def _stem(w): return w[:-1] if len(w) > 3 and re.search(r"[^s]s$", w) else w
def _words(text):
    return sorted({_stem(w) for w in _norm(text).split() if len(w) > 1 and w not in STOP and not w.isdigit()})
def _txt(h): return html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<(script|style|pre|svg)[\s\S]*?</\1>", " ", h)))
ALSO = {
 "agent-loop": ["ReAct loop", "tool loop", "turn loop"], "context": ["context window", "prompt assembly", "context rot"],
 "caching": ["prompt cache", "KV cache", "cache hit"], "compaction": ["summarization", "context compression", "auto-compact"],
 "memory": ["long-term memory", "CLAUDE.md", "AGENTS.md"], "tools": ["function calling", "tool use", "MCP"],
 "sandboxing": ["sandbox", "container", "isolation", "seatbelt", "landlock"], "permissions": ["approvals", "allowlist", "deny rules"],
 "orchestration": ["subagents", "multi-agent", "delegation"], "sessions": ["persistence", "resume", "event log", "checkpoints"],
 "evals": ["evaluation", "benchmarks", "tracing", "observability"], "opencode": ["sst opencode"], "claude-code": ["Anthropic CLI"],
 "codex": ["OpenAI Codex", "codex cli"], "pi": ["pi-mono", "pi agent"], "deepseek": ["DeepSeek harness"], "hermes": ["Nous Hermes agent"],
}
def build_search(srcdir, outdir, titles):
    E = []
    for src in sorted(srcdir.glob("*.html")):
        pid = src.stem; s = src.read_text(); t = titles.get(pid, pid)
        E.append([0, pid, t, "", ALSO.get(pid, []), " ".join(_words(_txt(s)))])
        parts = re.split(r"(<h[23][^>]*>[\s\S]*?</h[23]>)", s)
        for i in range(1, len(parts), 2):
            head = html.unescape(re.sub(r"<[^>]+>", "", parts[i])).strip()
            if head.lower() in ("references",): continue
            body = parts[i + 1] if i + 1 < len(parts) else ""
            E.append([1, pid, head, head, [], " ".join(_words(_txt(body)))])
        if pid == "glossary":
            for term, defn in re.findall(r"<tr><td>(?:<b>)?(.*?)(?:</b>)?</td><td>(.*?)</td>", s):
                E.append([5, pid, html.unescape(re.sub(r"<[^>]+>", "", term)), html.unescape(re.sub(r"<[^>]+>", "", defn)), [], ""])
    (outdir / "search.json").write_text(json.dumps({"e": E}, ensure_ascii=False, separators=(",", ":")))
    return len(E)
titles = dict(re.findall(r"\['([a-z0-9-]+)','([^']+)'", (root / "index.html").read_text().split("const NAV=")[1].split("const PAGES")[0]))
print(build_search(srcd, out, titles), "search entries")
