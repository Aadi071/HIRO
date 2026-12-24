# HIRO — Build Charter

The fixed reference we build against. Decisions are locked here so we don't relitigate them
mid-build. Companion to [`ARCHITECTURE.md`](ARCHITECTURE.md) (the end-state) and
[`COGNITION.md`](COGNITION.md) (the differentiating cognitive layer).

## Guiding principle
**Design for the final scalable, deployable system from day one — but ship in runnable
increments.** Every increment is production-shaped (stateless services, state in Postgres/Redis,
clean service boundaries) and always leaves us with something that runs. No throwaway code; no
premature 20-replica cluster either. We build the real thing, one working slice at a time.

## Locked decisions
| Decision | Choice | Implication |
|---|---|---|
| Target | Build toward the full scalable platform from the start | Real structure now, scale-out replicas when needed |
| Models | **Local Ollama default + hosted fallback** for the hardest passes | Provider-agnostic model *router*; hosted (Claude/GPT/Groq) used for reflection/consolidation quality |
| Frontend | **React / Next.js** (App Router, TypeScript) | Real SPA: auth, conversation sidebar, SSE streaming |
| Data | Postgres + pgvector (system of record), Redis (queue/pubsub/cache), MinIO (objects) | Stateless services from the start |
| Auth | JWT (access + refresh), Argon2 hashing, per-user isolation in a data-access layer | Multi-tenant safe by construction |
| Streaming | SSE relayed via Redis pub/sub (per `run_id`) | Works across API replicas |
| Migrations | Alembic | Versioned schema |
| Repo | Monorepo (below), evolving the current agent into `packages/core` | Keep the working agent; build around it |

## Target stack
- **Backend:** FastAPI (Python 3.12), the existing agent loop as a reusable core package.
- **Model layer:** provider-agnostic client (OpenAI-compatible) + a **router** that sends normal
  turns to local Ollama and heavy cognitive passes (reflection/consolidation) to a configurable
  hosted model.
- **DB:** Postgres 16 + pgvector; SQLAlchemy + Alembic migrations.
- **Async:** Redis — Streams for the job queue (acks/replay), pub/sub for streaming, plus cache
  and rate-limit counters.
- **Workers:** `agent` worker + `ingestion` worker (same image, different entrypoints).
- **Object storage:** MinIO locally (S3-compatible → swap for S3/GCS in cloud).
- **Frontend:** Next.js + TypeScript; EventSource for streaming; auth screens; chat + sidebar.
- **Infra:** docker-compose orchestrating web, api, agent-worker, ingestion-worker, postgres,
  redis, minio, ollama (+ nginx/pgbouncer as we scale). K8s-ready later, no code changes.
- **Quality:** pytest + GitHub Actions CI; an eval harness stood up early (agent + retrieval +
  cognitive metrics); structured logging → Prometheus/Grafana/OTel as it grows.

## Monorepo layout (target)
```
hiro/
├── apps/
│   ├── api/            # FastAPI: auth, conversations, enqueue turns, SSE stream
│   ├── agent-worker/   # consumes turn jobs, runs the agent loop
│   ├── ingestion/      # RAG: extract → chunk → embed → store
│   └── web/            # Next.js frontend
├── packages/
│   └── core/           # the agent: loop, tools, resilience, memory, model router
│                       #   (this is today's agent/src, promoted to a shared package)
├── infra/
│   ├── docker-compose.yml
│   └── migrations/     # Alembic
├── evals/              # scripted tasks + metrics
└── docs/               # ARCHITECTURE.md, COGNITION.md, this charter
```
The current `agent/src` (loop, tools, resilience, memory) becomes `packages/core` largely
intact — the loop and tool registry we built are exactly what the worker will run.

## Build order (each phase shippable)
- **Phase 0 — Foundation.** Restructure into the monorepo; promote the agent to `packages/core`;
  add Postgres/Redis/MinIO to compose; build the **model router** (local default + hosted
  fallback). *Outcome:* the existing agent runs from the new structure, unchanged behavior.
- **Phase 1 — Data + auth.** Alembic migrations for users/conversations/messages/memories
  (user-scoped); signup/login with JWT; data-access layer enforcing per-user isolation.
- **Phase 2 — API + worker + streaming.** FastAPI enqueues turns to Redis; agent-worker consumes
  and runs the loop; SSE streaming via Redis pub/sub. *Outcome:* multi-turn chat over HTTP, scalable-shaped.
- **Phase 3 — Frontend.** Next.js app: auth, conversation sidebar, live streaming of steps + answer.
- **Phase 4 — RAG.** Ingestion worker + `knowledge_search` tool + upload UI + collections.
- **Phase 5 — Cognitive layer.** Reflection loop first (learn from mistakes), then tiers +
  consolidation, then dual-coded encoding. Each measured by evals.
- **Cross-cutting (throughout):** evals, rate limits/quotas, observability, CI.

## Explicit non-goals (for now)
- No Kubernetes yet (compose proves the distributed design on one box; K8s is a later, code-free step).
- No autoscaling/multi-node until there's real load.
- No fine-tuning — HIRO improves via memory/reflection/RAG, not model training.

## Definition of "done" for the first milestone (Phases 0–3)
A user can sign up, log in, start a conversation, and have a real multi-turn, streaming,
tool-using conversation with HIRO — served by a stateless API + a separate worker over Redis,
all via `docker compose up`. That's HIRO v0.1: small, but genuinely the scalable architecture,
not a mock.

---
*Next: Phase 0 — restructure into the monorepo and build the model router, keeping the current
agent's behavior identical. That's the foundation everything else sits on.*
