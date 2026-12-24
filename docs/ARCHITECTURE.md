# HIRO — Architecture

**HIRO** is a multi-tenant, horizontally scalable, ChatGPT-style AI agent platform running
on local Ollama, with tool use, long-term memory, and a **RAG knowledge layer** you can keep
updating to enhance the agent's workflow. Docker Compose now, cloud later.

*Naming: HIRO is the product. Everything below refers to the current single-user agent as
"the agent" and the target system as "HIRO".*

This is a **design document**, not code. It defines the target system and a phased path
to build it from what already exists. Read it top to bottom once; then use the roadmap at
the end as the build backlog.

---

## 1. Requirements

### Functional
- **Accounts & auth** — users sign up, log in, and only see their own data.
- **Multi-turn conversations** — persistent chat threads (like ChatGPT's sidebar), each
  with full message history, resumable across sessions and devices.
- **Agentic responses** — every turn runs the existing agent loop: tool calling
  (calculator, web search, sandboxed code), long-term memory, failure recovery.
- **Live streaming** — tokens and intermediate steps (tool calls, memory hits) stream to
  the browser as they happen.
- **Per-user long-term memory** — the pgvector memory is scoped to each user.
- **RAG knowledge layer** — users (and admins) upload documents into knowledge collections;
  HIRO retrieves relevant, cited passages to ground its answers, and the corpus can be
  updated any time to evolve the agent's workflow without retraining.
- **Concurrent users** — many people using it at once without blocking each other.

### Non-functional
- **Horizontal scalability** — add capacity by adding stateless replicas, not bigger boxes.
- **Availability** — no single process is a hard dependency; a crashed worker doesn't lose
  the platform, only (at worst) one in-flight turn, which can be retried.
- **Latency** — first token should stream quickly; the UI must never block on a long run.
- **Isolation & safety** — untrusted tool code stays sandboxed; users are isolated;
  the system is rate-limited and observable.
- **Portability** — local Docker Compose today, Kubernetes-ready tomorrow, with no code
  rewrite (only config/manifests change).

### Constraints
- **Inference is local Ollama** — the LLM and embeddings are served by Ollama, which is the
  scarcest, slowest resource. Much of the design exists to use it efficiently and not let
  slow inference block web requests.
- **Solo/small team, incremental** — must be buildable in stages, each one shippable.

### Load assumptions (starting point, to revisit)
- Target ~100 concurrent active users, ~1–2 requests/sec of new turns.
- Each turn = 1–10 LLM calls (agent loop) + optional embedding calls, taking seconds.
- Inference throughput is the bottleneck: a single Ollama instance handles a handful of
  concurrent generations. **This is what we scale out.**

---

## 2. Current state → target gap

| Concern | Today (Days 1–8) | Target platform |
|---|---|---|
| Users | none (single local user) | accounts + auth, per-user isolation |
| Conversations | one-shot tasks, no history | persistent multi-turn threads |
| API | single FastAPI process, in-process thread | stateless API replicas behind a load balancer |
| Long agent runs | run inline in a request thread | offloaded to a worker pool via a queue |
| Streaming | in-process queue → SSE (one process only) | Redis pub/sub → SSE from any replica |
| Memory | one shared pgvector table | pgvector partitioned per user |
| Inference | one Ollama call site | pooled Ollama workers, bounded concurrency |
| State | module-level (breakers, memory) | externalized to Postgres/Redis (stateless services) |
| Deploy | run scripts locally | Docker Compose (scale replicas); K8s-ready |

The core insight: **make every web-facing process stateless, and push all state into
Postgres and Redis.** That single principle is what unlocks horizontal scaling.

---

## 3. High-level architecture

```mermaid
flowchart TB
  subgraph Client
    UI[Web UI: chat + streaming sidebar]
  end

  LB[Load balancer / ingress]

  subgraph API[API tier — stateless, N replicas]
    A1[FastAPI: auth, conversations, enqueue turns, SSE stream]
  end

  subgraph Workers[Agent worker tier — stateless, M replicas]
    W1[Agent worker: runs the agent loop]
  end

  subgraph Ingest[Ingestion worker tier]
    IW[Ingestion worker: extract, chunk, embed docs]
  end

  subgraph Infra
    R[(Redis: job queue + pub/sub + cache + rate limit)]
    PG[(Postgres + pgvector: users, conversations, messages, memory, knowledge chunks)]
    OLL[Ollama pool: LLM + embeddings]
    SBX[Sandbox executor: Docker/pool for code tool]
    OBJ[(Object storage: uploaded documents)]
  end

  UI -->|HTTPS / SSE| LB --> A1
  A1 -->|enqueue turn| R
  A1 -->|upload doc, enqueue ingest| OBJ
  A1 -->|read/write| PG
  W1 -->|consume jobs| R
  W1 -->|publish tokens/steps| R
  A1 -->|subscribe, relay as SSE| R
  W1 -->|LLM + embed| OLL
  W1 -->|persist messages/memory| PG
  W1 -->|run untrusted code| SBX
  W1 -->|knowledge_search retrieval| PG
  IW -->|consume ingest jobs| R
  IW -->|read raw docs| OBJ
  IW -->|embed chunks| OLL
  IW -->|store chunks| PG
```

The flow in one sentence: the **API** authenticates and owns conversation data and the
client connection; it drops each new turn onto a **Redis queue**; a **worker** picks it up,
runs the agent loop against **Ollama**, and publishes each token/step to **Redis pub/sub**;
the API relays those to the browser as **SSE**.

---

## 4. Component responsibilities

**Web UI (frontend).** A ChatGPT-style SPA: conversation sidebar, message thread, composer,
and a live-streaming assistant message that shows intermediate steps (tool calls, memory
recall). Talks to the API over HTTPS + SSE. Can start as a single-file page (like today's
`api.py` UI) and grow into a React/Next app.

**API tier (stateless FastAPI, N replicas).** Owns: authentication (issue/verify JWTs),
CRUD for conversations and messages, enqueuing turns, and the SSE endpoint that streams a
run back to the client. Holds **no** in-memory session or agent state — any replica can
serve any request. This is what sits behind the load balancer and scales first.

**Agent worker tier (stateless, M replicas).** Long-running processes that consume turn
jobs from the queue and execute the agent loop (the code you already built, refactored to
publish events to Redis instead of an in-process callback). Workers are where slow LLM
inference happens, so they scale independently of the API. A crashed worker just means its
job returns to the queue for retry.

**Redis.** The connective tissue, doing four jobs: (1) **job queue** decoupling request from
execution, (2) **pub/sub** so streaming works no matter which API replica holds the client
connection, (3) **cache** (sessions, rate-limit counters, hot config), (4) **rate limiting**.

**Postgres + pgvector.** The system of record: users, conversations, messages, and the
per-user vector memory. Accessed through a connection pooler (PgBouncer) so hundreds of
stateless workers/replicas don't exhaust connections.

**Ollama pool.** One or more Ollama instances serving the chat model and the embedding
model. Bounded concurrency in front of it (a semaphore or a dedicated inference queue) so we
never overload a GPU/CPU. Scaling this tier = more Ollama replicas (ideally GPU nodes).

**Sandbox executor.** The `run_python` tool's Docker sandbox, hardened for a shared,
multi-user setting (per-run ephemeral containers, strict resource caps, no network — as
today, but pooled and quota'd per user).

**Knowledge / RAG subsystem.** Two parts: **ingestion workers** that turn uploaded documents
into embedded, searchable chunks (offloaded to their own queue because embedding is heavy),
and a **`knowledge_search` tool** the agent calls to retrieve grounded, cited passages at
answer time. Detailed in §10.1.

**Object storage.** Holds the raw uploaded documents (S3/GCS in cloud; a local volume/MinIO
in Compose). The DB stores only chunks + metadata, not the original files.

---

## 5. Data model

```mermaid
erDiagram
  USERS ||--o{ CONVERSATIONS : owns
  CONVERSATIONS ||--o{ MESSAGES : contains
  USERS ||--o{ MEMORIES : has
  MESSAGES ||--o{ TOOL_CALLS : logs
  USERS ||--o{ COLLECTIONS : owns
  COLLECTIONS ||--o{ DOCUMENTS : groups
  DOCUMENTS ||--o{ CHUNKS : split_into

  USERS {
    uuid id PK
    text email UK
    text password_hash
    timestamptz created_at
  }
  CONVERSATIONS {
    uuid id PK
    uuid user_id FK
    text title
    timestamptz updated_at
  }
  MESSAGES {
    uuid id PK
    uuid conversation_id FK
    text role  "user|assistant|tool|system"
    text content
    jsonb tool_calls
    timestamptz created_at
  }
  MEMORIES {
    uuid id PK
    uuid user_id FK
    text content
    vector embedding
  }
  TOOL_CALLS {
    uuid id PK
    uuid message_id FK
    text tool_name
    jsonb args
    text result
  }
  COLLECTIONS {
    uuid id PK
    uuid owner_id FK
    text name
    bool shared
  }
  DOCUMENTS {
    uuid id PK
    uuid collection_id FK
    text title
    text source_type  "pdf|md|html|txt"
    text object_key
    text status  "pending|ready|failed"
  }
  CHUNKS {
    uuid id PK
    uuid document_id FK
    uuid collection_id FK
    int chunk_index
    text content
    vector embedding
    jsonb metadata
  }
```

Key changes from today: **everything is scoped by `user_id`**. Memory retrieval becomes
`WHERE user_id = :uid ORDER BY embedding <=> :q` (add a composite/partial index, or partition
the table by user as it grows). Conversation history is reconstructed from `MESSAGES` per
thread — that's the multi-turn context, distinct from the cross-session `MEMORIES`.

The **RAG layer** adds three tables: `COLLECTIONS` (named knowledge bases, per-user or
`shared` org-wide), `DOCUMENTS` (uploaded sources with an ingestion `status`), and `CHUNKS`
(the embedded, searchable passages). `knowledge_search` queries `CHUNKS` filtered by the
collections a user may access. Note `CHUNKS` and `MEMORIES` are **separate on purpose** —
different sources, lifecycles, and trust levels (see §10.1).

---

## 6. Request lifecycle (a single turn)

```mermaid
sequenceDiagram
  participant B as Browser
  participant API as API replica
  participant R as Redis
  participant W as Worker
  participant O as Ollama
  participant PG as Postgres

  B->>API: POST /conversations/{id}/messages (JWT, text)
  API->>PG: insert user message
  API->>R: enqueue turn job {conversation_id, user_id}
  API-->>B: 202 + run_id
  B->>API: GET /runs/{run_id}/stream (SSE)
  API->>R: SUBSCRIBE run:{run_id}
  W->>R: BLPOP turn job
  W->>PG: load conversation history + retrieve user memories
  loop agent loop (bounded iterations)
    W->>O: chat.completions (history + tools)
    O-->>W: tokens / tool calls
    W->>R: PUBLISH run:{run_id} {token|tool_call|...}
    R-->>API: message
    API-->>B: SSE event
    W->>W: execute tools (sandbox / search)
  end
  W->>PG: persist assistant message + new memories
  W->>R: PUBLISH run:{run_id} {final}
  R-->>API: final
  API-->>B: SSE final; close
```

**Why the queue + pub/sub instead of running inline (as today):** with multiple API
replicas behind a load balancer, the replica that starts a run may not be the one holding
the client's SSE connection. Decoupling via Redis means **any** worker can run the job and
**any** API replica can stream it, by subscribing to a per-run channel. This is the single
most important change that makes streaming survive horizontal scaling.

---

## 7. Concurrency & queue design

- **Queue:** Redis list (`BLPOP`) for v1 simplicity; upgrade to Redis Streams (consumer
  groups, acks, replay) or a broker (RabbitMQ/NATS) when you need delivery guarantees and
  visibility. Jobs are small: `{run_id, conversation_id, user_id}` — never the whole history.
- **Workers:** a pool of identical consumers. Scale by count. Each worker processes one turn
  at a time (or a small bounded number) so a slow LLM call doesn't starve others.
- **Inference concurrency:** put a semaphore / dedicated queue in front of Ollama so total
  concurrent generations ≤ what the hardware can serve. Backpressure here is expected and
  fine — better a short queue wait than thrashing the GPU.
- **Idempotency & retries:** each job carries a `run_id`; workers use at-least-once
  semantics with idempotent writes (upsert the assistant message keyed by `run_id`) so a
  retried job after a crash doesn't duplicate output. Dead-letter jobs that fail repeatedly.
- **Timeouts:** per-turn wall-clock cap; the iteration limit and per-tool circuit breakers
  you already built move into the worker unchanged.

---

## 8. Streaming across replicas (deep dive)

The hard part of "ChatGPT-style streaming" at scale is that SSE/WebSocket connections are
**sticky to one API process**, but work happens in a **different** worker process. Solution:

1. Client opens `GET /runs/{run_id}/stream` on whatever API replica the LB routes to.
2. That replica `SUBSCRIBE`s to the Redis channel `run:{run_id}`.
3. The worker `PUBLISH`es every token/step to that channel.
4. The API replica forwards each message to the client as an SSE `data:` frame.

This keeps API replicas stateless and lets streaming work regardless of which
worker/replica pairing the load balancer chooses. WebSockets are an alternative to SSE if
you later need bidirectional control (stop button, edits); the Redis relay pattern is the
same. For missed frames on reconnect, back the channel with a short Redis Stream so a
reconnecting client can replay from an offset.

---

## 9. Auth & multi-tenancy

- **AuthN:** email+password (Argon2/bcrypt hashes) issuing short-lived **JWT access tokens**
  + refresh tokens; or delegate to an identity provider (Auth0/Clerk/Cognito) later. The API
  verifies the JWT on every request; workers trust the `user_id` embedded in the job.
- **AuthZ / isolation:** every query is scoped by `user_id`. Conversations, messages, and
  memories are filtered by the authenticated user — enforced in a data-access layer, not
  ad hoc, so isolation isn't one forgotten `WHERE` clause away from a leak.
- **Per-user memory:** memory writes/reads always include `user_id`; one user can never
  retrieve another's memories.
- **Secrets:** API keys (Tavily, etc.) live in env/secret manager, never in the DB or client.

---

## 10. Tool execution at scale

The `run_python` sandbox is now shared infrastructure serving untrusted code from many
users, so harden and bound it:

- **Ephemeral, per-run containers** (as today) — network off, CPU/memory/pids capped,
  read-only fs, non-root, hard timeout.
- **Per-user quotas & rate limits** on code execution and web search (Redis counters) to
  stop one user starving the pool or running up search costs.
- **A sandbox pool / concurrency cap** so total simultaneous containers stay within host
  capacity; queue overflow rather than fork-bomb the box.
- **Stronger isolation for production** — gVisor or Firecracker microVMs when moving to
  cloud and running genuinely untrusted code at scale (noted as the upgrade path in the
  study guide's Topic 5).

Other agent concerns that belong here as the platform grows: a **tool registry per user/plan**
(gate expensive tools by tier), **guardrails/moderation** on inputs and tool outputs,
**prompt-injection defenses** for web-search content, and **structured tool result caching**.

---

## 10.1 RAG / Knowledge subsystem — HIRO's knowledge layer

RAG (Retrieval-Augmented Generation) gives HIRO a body of curated knowledge it can look
things up in — product docs, runbooks, workflow guides, policies, uploaded files — and
ground its answers in, with citations. Because you can add and re-ingest documents any time,
**HIRO's knowledge and workflow improve without retraining the model.**

### Memory vs RAG — why both, kept separate
They're both pgvector retrieval, but they are different systems and must not be merged:

| | Long-term **memory** (`MEMORIES`) | **RAG** knowledge (`CHUNKS`) |
|---|---|---|
| Source | facts the agent *learned* about a user | documents you *curate and upload* |
| Written by | the agent, automatically | admins/users, deliberately |
| Trust | inferred, fuzzy | authoritative, citable |
| Lifecycle | grows organically per user | versioned; re-ingested when docs change |
| Scope | one user | per-user or shared org collections |
| Answer role | "what I remember about you" | "what the source material says" |

### Ingestion pipeline (write path — async, its own queue)
Embedding a large document is heavy, so ingestion runs on dedicated workers, off the request
path:

```
upload ─► object storage ─► enqueue ingest job ─► ingestion worker:
   extract text (pdf/docx/md/html)
   → chunk (structure-aware, ~500–1000 tokens, with overlap)
   → embed each chunk (Ollama nomic-embed-text)
   → INSERT into CHUNKS (content, embedding, metadata)
   → mark DOCUMENT status = ready
```

Document `status` (`pending → ready/failed`) lets the UI show progress and lets re-ingestion
replace a document's chunks atomically when the source changes.

### Retrieval (read path — a tool the agent calls)
`knowledge_search(query, collection?)` is registered like any other tool (it slots into the
existing registry with zero loop changes):

1. Embed the query; find nearest `CHUNKS` by cosine distance, **filtered to collections the
   user may access**.
2. **Hybrid retrieval** — combine vector similarity with keyword/full-text (Postgres
   `tsvector`) and rerank, so exact terms and paraphrases both hit (the approach from your
   Project 3).
3. Return the top passages **with source citations**; the agent grounds its answer in them
   and cites, rather than inventing.

### "Enhance its workflow"
Point a shared collection at your internal process docs / SOPs / playbooks. HIRO then follows
and references those procedures, and when you update a doc and re-ingest, its behavior updates
with it — a controllable, auditable way to steer the agent that beats stuffing everything into
the system prompt.

### Scaling & quality
- **Ingestion** scales on its own queue depth (independent of chat traffic); embedding is the
  cost, so batch and cache.
- **Retrieval** is a fast pgvector query; tune HNSW params and cache hot queries in Redis.
- **Quality levers:** chunk size/overlap, hybrid weighting, reranking, a relevance threshold
  (skip injecting weak matches), and an eval set measuring retrieval precision@k.

---

## 11. Scaling strategy (per tier)

| Tier | Bottleneck | How to scale | Notes |
|---|---|---|---|
| Web UI | static assets | CDN | fully cacheable |
| API | connections, CPU | add stateless replicas behind LB | no sticky sessions needed |
| Workers | LLM wall-clock | add worker replicas | scale on queue depth |
| Ollama | GPU/CPU inference | add Ollama replicas; route by load | the real cost driver; GPU nodes |
| Postgres | connections, writes | PgBouncer pooling; read replicas; partition memory | vector index tuning (HNSW params) |
| Redis | throughput | single node → cluster | queue + pub/sub + cache |
| Sandbox | host resources | pool + per-user quota | isolate on dedicated nodes |

**Autoscaling signal:** scale **workers on Redis queue depth** (jobs waiting), and **API on
CPU/connections**. Ollama scales on inference-queue wait time. This decoupling is why the
queue exists: web traffic and inference capacity scale on different signals.

---

## 12. Reliability

- **No single point of failure among app tiers:** API and workers are replicated; losing one
  degrades capacity, not availability. Postgres and Redis get HA (managed/replicated) in cloud.
- **At-least-once + idempotent writes** for turns; dead-letter queue for poison jobs.
- **Health checks & readiness probes** on every service; the LB drops unhealthy replicas.
- **Graceful degradation** (already in the code): tool failures return as results, circuit
  breakers isolate flaky tools, memory disables cleanly if the DB is unreachable.
- **Backpressure over collapse:** bounded queues and inference concurrency; shed or queue
  load rather than melt down.

---

## 13. Observability

- **Structured logs** (JSON) with a `run_id`/`user_id`/`conversation_id` correlation id
  threaded from API → queue → worker → Ollama, so one turn is traceable end to end.
- **Metrics** (Prometheus): request rate/latency, queue depth, worker utilization, inference
  latency and tokens/sec, tool call counts + failure rates, circuit-breaker state, DB pool
  usage. Dashboards in Grafana (ties into your Project 6).
- **Tracing** (OpenTelemetry): spans across API → worker → Ollama → tools for latency
  breakdowns.
- **Evals** (from Day 9): a scripted suite run in CI to catch regressions in agent behavior.

---

## 14. Security, safety & cost

- **Rate limiting** per user/IP at the API (Redis token bucket) — reuse your Project 2 work.
- **Input/output moderation** hooks for a real deployment; **prompt-injection** handling for
  tool/web content.
- **Cost controls:** since inference is local the marginal cost is hardware, but still cap
  per-user tokens/day, tool usage, and concurrent runs. **Model routing** — a small fast
  model for simple turns, a larger one for hard ones — stretches capacity.
- **Data privacy:** per-user isolation, encryption at rest/in transit, a data-deletion path.

---

## 15. Deployment

### Local — Docker Compose (now)

Services: `web` (UI), `api` (FastAPI), `worker` (agent), `ingestion-worker` (RAG),
`postgres` (pgvector), `redis`, `minio` (object storage), `ollama`, plus optionally
`pgbouncer` and `nginx` (LB). Scale the stateless tiers on one machine:

```bash
docker compose up -d --scale api=3 --scale worker=4
```

`api` and `worker` are the same image with different entrypoints. Ollama runs as a service
(or on the host with GPU passthrough). This proves the whole distributed design on one box.

### Cloud-ready (later)

- **Kubernetes**: each tier a Deployment; **HPA** autoscaling (workers on queue-depth via a
  custom/KEDA metric, API on CPU); an Ingress + managed load balancer; Ollama on a GPU node
  pool.
- **Managed Postgres** (with pgvector) and **managed Redis** for HA and backups.
- **Object storage** (S3/GCS) for file uploads/attachments when you add them.
- **Secrets** via the platform secret manager. No app code changes — only manifests/config,
  because the app is already stateless and externalized.

---

## 16. Key trade-offs (made explicit)

| Decision | Why | Cost / what we accept | Revisit when |
|---|---|---|---|
| Queue + workers (not inline) | scale + streaming across replicas | more moving parts, Redis dependency | never — foundational |
| Redis pub/sub for streaming | stateless API replicas | at-least-once frames; add Stream for replay | need guaranteed/replayable streams |
| SSE (not WebSocket) | simple, one-way, HTTP-native | no client→server mid-stream signals | need stop/interrupt/edit controls |
| JWT auth | stateless verification | revocation is harder | need instant session kill → use sessions/IdP |
| Ollama (local) | free, private, no per-token cost | you own scaling/GPU capacity | need burst scale → add hosted fallback |
| Redis list queue (v1) | simplest | no acks/replay | need delivery guarantees → Streams/broker |
| Shared pgvector table + user_id filter | simple start | scan cost as it grows | large data → partition per user |
| RAG memory kept separate from learned memory | different trust/lifecycle/source | two retrieval paths to maintain | never — merging them muddies grounding |
| Async ingestion via its own queue | embedding is heavy, keep chat fast | eventual consistency (docs "pending") | fine — surface status in the UI |

---

## 17. Build roadmap (phased — this becomes our backlog)

Each phase is shippable and testable on its own. We build in this order:

1. **Externalize state.** Move circuit-breaker state and config out of module globals; add
   Redis. Nothing user-facing changes, but the code becomes replica-safe.
2. **Persistence & data model.** Add Postgres tables (users, conversations, messages);
   refactor memory to be `user_id`-scoped. Conversations become durable.
3. **Auth.** Signup/login, JWT issue/verify, per-user data isolation in a data-access layer.
4. **Queue + worker split.** Extract the agent loop into a worker process consuming a Redis
   queue; API only enqueues. Add idempotency + retries.
5. **Streaming across replicas.** Replace the in-process event queue with Redis pub/sub;
   API SSE endpoint subscribes per `run_id`.
6. **Multi-turn conversations.** Load thread history into the agent's context each turn;
   wire the UI's conversation sidebar.
7. **Frontend.** Grow the single-file page into a real chat UI (sidebar, streaming steps,
   auth screens).
8. **Compose scale-out.** docker-compose with `--scale`, PgBouncer, an nginx/LB; verify N
   API + M worker replicas work end to end.
9. **RAG knowledge layer.** Object storage + ingestion workers (extract/chunk/embed),
   `COLLECTIONS`/`DOCUMENTS`/`CHUNKS` tables, the `knowledge_search` tool with hybrid
   retrieval + citations, and a document-upload UI. This is the HIRO differentiator.
10. **Hardening.** Rate limits, quotas, observability (logs/metrics/traces), evals in CI
    (including retrieval precision@k), sandbox quotas.
11. **Cloud-ready.** K8s manifests, HPA, managed Postgres/Redis, GPU Ollama pool, managed
    object storage.

Phases 1–5 are the architectural heavy lifting (turning a single process into a distributed
system). 6–8 make it feel like ChatGPT. 9 adds the RAG knowledge layer. 10–11 make it
production-grade.

12. **Cognitive layer.** Reflective memory (learn from mistakes), human-like tiered memory +
    consolidation, and dual-coded verbal+visual/narrative cognition — HIRO's deepest
    differentiator. Full design in [`COGNITION.md`](COGNITION.md).

## 18. What we'd revisit as it grows

- **Queue** list → Streams/broker once delivery guarantees and replay matter.
- **Memory** shared table → per-user partitions/sharding; smarter retrieval (hybrid search,
  reranking, episodic vs semantic split).
- **RAG** basic chunking → semantic/agentic chunking, reranker models, multi-vector /
  parent-document retrieval, per-collection embedding models, and knowledge-freshness jobs.
- **Ollama** single pool → multi-model routing + hosted fallback for burst capacity.
- **Auth** homegrown JWT → managed IdP as user count and compliance needs grow.
- **Streaming** SSE → WebSockets when bidirectional controls (stop/regenerate/edit) arrive.

---

*Next step: start Phase 1 (externalize state + add Redis). Say the word and we'll build HIRO
the same way we built Days 1–8 — one runnable increment at a time.*
