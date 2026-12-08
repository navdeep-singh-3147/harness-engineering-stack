import html, re, pathlib
root = pathlib.Path(__file__).parent
code = root / "code"
out = root / "pages"; out.mkdir(exist_ok=True)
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
print(len(list(out.glob("*.html"))), "pages")
