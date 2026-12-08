# Harness Engineering Docs

Deep-dive documentation on **agent harness engineering**: the code around a language model that turns it into a working agent.

**Read it:** https://navdeep-singh-3147.github.io/harness-engineering-stack/

## What's inside

- **Primitives**: the agent loop, context engineering, prompt caching, compaction, memory, tools, sandboxing, permissions, orchestration, sessions, and observability and evals.
- **Harnesses**: Pi and OpenCode, with one page per subsystem; Claude Code, Codex, OpenClaw, Hermes Agent and DeepSeek Harness, one page each so far. Each page is written from the harness's source code at a named commit.
- **Build and practice**: a reference architecture, a week-by-week build plan, scaling and cost, a production casebook, a research program, self-test questions and a glossary.

Each page has explanation, interactive diagrams, runnable Python, and numbered citations to source files and papers.

## Layout

```
index.html   single-page shell: sidebar, routing, diagrams, simulators
src/         page sources; {{code:NAME}} includes code/NAME
code/        the Python models shown on the pages (standard library only)
pages/       built pages served by the site
build.py     builds src/ into pages/ and checks citation numbers
```

## Build and run locally

```bash
python3 build.py              # regenerate pages/
python3 -m http.server 8000   # then open http://localhost:8000
```

Every script in `code/` runs on its own, for example `python3 code/oc_compaction.py`. (`oc_snapshot.py` needs `git` installed.)

## Accuracy

Harness code changes quickly. Every factual claim names the file and commit it came from; check the current source before relying on a detail.
