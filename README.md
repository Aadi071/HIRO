# HIRO — a self-learning AI agent platform

HIRO is a self-hosted, multi-tenant AI agent that runs entirely on **local LLMs** (Ollama)
— free and private — and keeps learning on its own. It combines a scalable agent platform
(tool use, RAG, streaming, auth) with a **self-sustaining cognitive layer**: it remembers,
learns from its mistakes, gets curious, consolidates its memory like sleep, and forgets the
trivial — with no user trigger required.

> Built as a portfolio project (Project 8). 87 passing tests. Everything runs locally on
> Ollama; a hosted model can optionally be used for the heavier "thinking" passes.

---

## What it does

**Agent core**
- Tool-calling orchestration loop (propose → execute → feed-back → repeat)
- Tools: calculator, web search (Tavily), and **sandboxed code execution** (throwaway Docker
  container: no network, capped CPU/memory, non-root, hard timeout)
- Failure recovery: per-tool **circuit breakers**, iteration limit, exponential backoff

**Platform (multi-tenant, horizontally scalable)**
- Stateless **FastAPI** API + separate **agent workers**, decoupled by **Redis** (job queue +
  event-log streaming) — scale by adding workers
- **JWT sessions** (access + refresh, auto-refresh), Argon2 password hashing, per-user isolation
- **Postgres + pgvector**; **MinIO** for document storage; Alembic migrations
- **RAG**: upload documents → chunk/embed → `knowledge_search` tool with cited answers
- Provider-agnostic **model router**: local by default, hosted fallback for heavy passes
- Hardening: rate limits, health checks, structured logs, CI, Dockerized `--scale`

**Cognitive layer (the differentiator)**
- **Tiered memory**: episodic (events) → semantic (facts) → procedural (lessons)
- **Salience-weighted recall** (relevance + recency + importance) with reinforcement + decay
- **Reflection**: learns a lesson from failures and corrections, and recalls it next time
- **Dual-coded memory**: each durable fact gets an analogy, and concepts are wired into a
  **concept graph** for associative recall
- **Self-propelled curiosity**: after chats it queues topics it was fuzzy on, and in idle time
  it studies them — or probes its own **knowledge frontier** to learn with zero user input
- **Autonomous consolidation** ("sleep"): distills episodes into facts/lessons and decays the
  stale — self-triggering, on a budget
- **Daily learning** at a set time (cron-like) + **learning-progress steering** (explores where
  it's actually improving)
- **Provenance + learning journal**: every memory is tagged by source and confidence, and you
  can review/prune what HIRO taught itself

**Interfaces**
- **Next.js "second brain"** web app (dark, streaming chat, sidebar)
- **🧠 Brain viewer** — an interactive neural concept-graph, memory panels, teach-it-yourself,
  and the learning journal
- A terminal CLI, and a built-in tester page

See `docs/ARCHITECTURE.md`, `docs/COGNITION.md`, and `docs/BUILD-CHARTER.md` for the deep design.

---

## Quickstart

```bash
# 1. Infra
docker compose up -d                       # postgres + redis + minio
alembic upgrade head                       # app schema (memory tables self-migrate)

# 2. Local models (Ollama running on the host)
ollama pull llama3.1:8b                     # chat/agent model
ollama pull nomic-embed-text                # embeddings

# 3. Config
cp .env.example .env                        # add TAVILY_API_KEY for web search (optional)

# 4. Run (two processes — the scalable split)
python -m src.worker                        # terminal A: agent + autonomous cognition
python -m src.api                           # terminal B: http://localhost:8000

# 5. (Optional) real frontend
cd web && npm install && npm run dev        # http://localhost:3000
```

Open **http://localhost:8000** (or :3000), sign up, and chat. Click **🧠 Brain** to watch its
mind grow. For sharper self-study, set `HEAVY_ENABLED=true` + a hosted key in `.env`.

Full containerized scale-out:
```bash
docker compose --profile app up --build --scale worker=3
```

---

## How HIRO learns (all automatic)

| Channel | Trigger | Weight |
|---|---|---|
| You teach it (Brain → Teach) | user | highest |
| From conversations | after each chat | high |
| From mistakes (reflection) | failure / 👎 correction | high |
| Self-propelled curiosity | idle time (queue + knowledge frontier) | low |
| Daily deep-dive | cron time (`LEARN_AT_HOUR`) | low |
| Consolidation ("sleep") | idle, when new episodes accrue | — |

## Scripts

```bash
python -m src.main               # terminal CLI (single-user)
python -m scripts.test_memory    # memory round-trip check
python -m scripts.consolidate    # manual sleep pass
python -m scripts.learn [n]      # manual self-learning cycle
python -m scripts.show_graph     # print the concept graph
python -m scripts.eval           # retrieval precision eval
pytest -q                        # 87 unit/integration tests
```

## Repo layout

```
src/            agent loop, tools, resilience, memory (+ cognition), knowledge (RAG),
                api, worker, scheduler, bus, auth, db, model router
web/            Next.js "second brain" frontend
migrations/     Alembic
scripts/        cli helpers, consolidation, learning, eval
docs/           ARCHITECTURE, COGNITION, BUILD-CHARTER
tests/          pytest suite
```

## Honest limits
- Cognition quality tracks model quality — `llama3.1:8b` is decent, a hosted model is sharper
  for the heavy passes. The `run_python` sandbox needs Docker (disabled in the containerized
  worker; run a local worker for it). Self-learned facts are low-confidence by design — use the
  learning journal to prune. Remaining roadmap: cloud/Kubernetes deploy, PDF ingestion, and the
  visual half of dual-coding (needs a local vision model).
