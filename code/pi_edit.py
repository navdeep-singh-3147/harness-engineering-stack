"""Pi's edit tool semantics, ported from coding-agent/src/core/tools/edit.ts and edit-diff.ts.

  * edits[] are matched against the ORIGINAL file, not incrementally
  * each oldText must occur exactly once; overlapping edits are rejected
  * exact match first; if that fails, a fuzzy match in a normalized view:
    NFKC, trailing whitespace stripped per line, smart quotes -> ASCII,
    Unicode dashes -> '-', special spaces -> ' '
  * CRLF files stay CRLF: matching happens on an LF view, the result is
    written back with the file's own line endings
  * an edit that changes nothing is an error (it usually means a mismatch)
Run: python pi_edit.py
"""
import re, unicodedata

def to_lf(t): return t.replace("\r\n", "\n").replace("\r", "\n")

def fuzzy(t):
    t = unicodedata.normalize("NFKC", t)
    t = "\n".join(l.rstrip() for l in t.split("\n"))
    t = re.sub("[‘’‚‛]", "'", t)
    t = re.sub("[“”„‟]", '"', t)
    t = re.sub("[‐-―−]", "-", t)
    return re.sub("[  -   　]", " ", t)

class EditError(Exception): pass

def apply_edits(path, original, edits):
    crlf = "\r\n" in original
    base = to_lf(original)
    used_fuzzy = False
    if not all(to_lf(e["oldText"]) in base for e in edits):     # any miss -> work in the fuzzy view
        base, used_fuzzy = fuzzy(base), True
    spans = []
    for i, e in enumerate(edits):
        old = fuzzy(to_lf(e["oldText"])) if used_fuzzy else to_lf(e["oldText"])
        n = base.count(old)
        if n == 0:
            raise EditError(f"Could not find edits[{i}] in {path}. The oldText must match exactly.")
        if n > 1:
            raise EditError(f"Found {n} occurrences of edits[{i}] in {path}. Each oldText must be unique. "
                            "Please provide more context to make it unique.")
        start = base.index(old)
        spans.append((start, start + len(old), to_lf(e["newText"]), i))
    spans.sort()
    for (s1, e1, _, i1), (s2, e2, _, i2) in zip(spans, spans[1:]):
        if s2 < e1:
            raise EditError(f"edits[{i1}] and edits[{i2}] overlap in {path}. Merge them into one edit.")
    out, pos = [], 0
    for s, e, new, _ in spans:
        out.append(base[pos:s]); out.append(new); pos = e
    out.append(base[pos:])
    result = "".join(out)
    if result == base:
        raise EditError(f"No changes made to {path}. The replacements produced identical content.")
    if crlf: result = result.replace("\n", "\r\n")
    return result, used_fuzzy

if __name__ == "__main__":
    src = "def ttl(s):\r\n    return s * 1000  \r\n\r\ndef log(msg):\r\n    print(“auth: ” + msg)\r\n"
    cases = [
        ("two disjoint edits", [{"oldText": "return s * 1000", "newText": "return s * 1_000"},
                                {"oldText": "def log(msg):", "newText": "def log(msg: str):"}]),
        ("model typed ASCII quotes", [{"oldText": 'print("auth: " + msg)', "newText": 'logger.info("auth: %s", msg)'}]),
        ("ambiguous oldText", [{"oldText": "def ", "newText": "async def "}]),
        ("overlapping edits", [{"oldText": "def ttl(s):\n    return", "newText": "x"},
                               {"oldText": "return s * 1000", "newText": "y"}]),
        ("no-op edit", [{"oldText": "def ttl(s):", "newText": "def ttl(s):"}]),
    ]
    for label, edits in cases:
        try:
            out, fz = apply_edits("auth.py", src, edits)
            print(f"{label:<26} ok{' (fuzzy match)' if fz else ''}; CRLF kept: {chr(13)+chr(10) in out}")
            print("   " + out.replace("\r\n", "\\r\\n\n   ").rstrip())
        except EditError as e:
            print(f"{label:<26} error: {e}")
