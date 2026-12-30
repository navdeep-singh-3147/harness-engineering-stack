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
