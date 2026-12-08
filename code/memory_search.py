"""memory_search.py - file memory with hybrid (BM25 + vector) search. Run: python memory_search.py
Standard library only. The 'embedding' is a hashed bag of character trigrams so the demo runs offline;
swap embed() for a real embedding model in production."""
import math, re, collections, hashlib

def chunk(text, size=400, overlap=80):
    """~400-token windows with 80 tokens of overlap (OpenClaw's defaults), using words as tokens."""
    words = text.split()
    step = size - overlap
    for i in range(0, max(1, len(words) - overlap), step):
        yield " ".join(words[i:i + size])

def tokenize(s):
    return re.findall(r"[a-z0-9][a-z0-9\-_.]*", s.lower())

class BM25:
    def __init__(self, docs, k1=1.5, b=0.75):
        self.docs = [tokenize(d) for d in docs]
        self.k1, self.b = k1, b
        self.avg = sum(map(len, self.docs)) / max(1, len(self.docs))
        self.df = collections.Counter(t for d in self.docs for t in set(d))
        self.n = len(self.docs)

    def score(self, query, i):
        d, tf, s = self.docs[i], collections.Counter(self.docs[i]), 0.0
        for t in tokenize(query):
            if t not in tf:
                continue
            idf = math.log(1 + (self.n - self.df[t] + 0.5) / (self.df[t] + 0.5))
            s += idf * tf[t] * (self.k1 + 1) / (tf[t] + self.k1 * (1 - self.b + self.b * len(d) / self.avg))
        return s

def embed(text, dim=256):
    v = [0.0] * dim
    t = " " + text.lower() + " "
    for i in range(len(t) - 2):
        v[int(hashlib.md5(t[i:i + 3].encode()).hexdigest(), 16) % dim] += 1
    n = math.sqrt(sum(x * x for x in v)) or 1
    return [x / n for x in v]

def cosine(a, b):
    return sum(x * y for x, y in zip(a, b))

def normalize(scores):
    lo, hi = min(scores), max(scores)
    return [0.0 if hi == lo else (s - lo) / (hi - lo) for s in scores]

class Memory:
    def __init__(self, files):                     # {path: text}
        self.chunks = [(p, c) for p, t in files.items() for c in chunk(t)]
        self.bm25 = BM25([c for _, c in self.chunks])
        self.vecs = [embed(c) for _, c in self.chunks]

    def search(self, query, k=3, w_vec=0.7):
        q = embed(query)
        text = normalize([self.bm25.score(query, i) for i in range(len(self.chunks))])
        vec = normalize([cosine(q, v) for v in self.vecs])
        ranked = sorted(range(len(self.chunks)), key=lambda i: w_vec * vec[i] + (1 - w_vec) * text[i], reverse=True)
        return [(round(w_vec * vec[i] + (1 - w_vec) * text[i], 3), *self.chunks[i]) for i in ranked[:k]]

if __name__ == "__main__":
    mem = Memory({
        "memory/2026-12-01.md": "Team uses pnpm, never npm. The lockfile is pnpm-lock.yaml.",
        "memory/2026-12-03.md": "JIRA-4412 flaky auth test: fix merged on 3 Dec after a timezone bug.",
        "memory/2026-12-05.md": "Staging deploys: run make release, then approve the rollout in Argo.",
        "MEMORY.md": "Notes on package publishing to the internal registry and versioning rules.",
    })
    for q in ["pnpm lockfile", "JIRA4412 status", "staging deploys argo"]:   # exact, typo, multi-word
        for w in (0.0, 0.7, 1.0):
            top = mem.search(q, k=1, w_vec=w)[0]
            print(f"{q!r:<36} w_vec={w:.1f} -> {top[1]}")
