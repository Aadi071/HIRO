"""Central configuration, loaded once from the environment.

The agent talks to any OpenAI-compatible endpoint. By default that's a local
Ollama server (free, no key needed). Point it at Groq or Gemini later by
changing OPENAI_BASE_URL / OPENAI_API_KEY / AGENT_MODEL — the code doesn't change.
"""
import os

from dotenv import load_dotenv

# override=True so values in .env always win over any stale shell/OS variable
# (a common gotcha that silently shadows your config).
load_dotenv(override=True)

# --- Endpoint (OpenAI-compatible) ---
BASE_URL = os.getenv("OPENAI_BASE_URL", "http://localhost:11434/v1")
# Ollama ignores the key's value but the OpenAI SDK requires a non-empty string.
API_KEY = os.getenv("OPENAI_API_KEY", "ollama")
MODEL = os.getenv("AGENT_MODEL", "qwen3:8b")

# --- Tools ---
# Free key from https://tavily.com. If unset, the web_search tool is not
# registered and the agent runs with whatever other tools are available.
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")

# --- Code execution sandbox (Day 3) ---
# Docker image the sandbox runs untrusted code in. python:3.12-slim is small and
# has no extra packages (least privilege). Pull once with: docker pull python:3.12-slim
SANDBOX_IMAGE = os.getenv("SANDBOX_IMAGE", "python:3.12-slim")
# Hard wall-clock limit (seconds). The container is force-killed if it overruns.
SANDBOX_TIMEOUT = int(os.getenv("SANDBOX_TIMEOUT", "10"))

# --- Agent loop safety ---
# Hard cap on how many times the loop may run for a single task. The single most
# important safety valve: without it a confused model turn can loop forever
# (see study-guide Topic 6).
MAX_ITERATIONS = int(os.getenv("MAX_ITERATIONS", "10"))

# --- Failure recovery / circuit breakers (Day 4) ---
# Consecutive failures before a tool's breaker opens (stops calling it).
CB_FAILURE_THRESHOLD = int(os.getenv("CB_FAILURE_THRESHOLD", "3"))
# How long (seconds) a breaker stays open before allowing one trial call.
CB_COOLDOWN_SECONDS = int(os.getenv("CB_COOLDOWN_SECONDS", "30"))
# Exponential backoff retries for transient LLM API errors (rate limit / network).
LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "3"))

# --- Long-term memory: Postgres + pgvector (Days 5-6) ---
# Connection string for the vector store. Matches docker-compose.yml defaults.
# If the DB is unreachable, memory is disabled and the agent still runs.
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://agent:agent@localhost:5432/agent")
# Embedding model served by Ollama. Pull it with:  ollama pull nomic-embed-text
# EMBED_DIM MUST match the model's output dimension (nomic-embed-text -> 768).
EMBED_MODEL = os.getenv("EMBED_MODEL", "nomic-embed-text")
EMBED_DIM = int(os.getenv("EMBED_DIM", "768"))
# How many memories to retrieve, and the max cosine distance to consider relevant
# (0 = identical, 2 = opposite). Above this, a memory is treated as irrelevant and
# not injected — prevents polluting the prompt with noise.
MEMORY_TOP_K = int(os.getenv("MEMORY_TOP_K", "5"))
MEMORY_MAX_DISTANCE = float(os.getenv("MEMORY_MAX_DISTANCE", "0.6"))
# Salience-weighted recall (Generative-Agents style): rank relevant candidates by a
# blend of relevance + recency + importance, not distance alone.
MEMORY_CANDIDATE_POOL = int(os.getenv("MEMORY_CANDIDATE_POOL", "20"))
MEMORY_W_RELEVANCE = float(os.getenv("MEMORY_W_RELEVANCE", "1.0"))
MEMORY_W_RECENCY = float(os.getenv("MEMORY_W_RECENCY", "0.5"))
MEMORY_W_IMPORTANCE = float(os.getenv("MEMORY_W_IMPORTANCE", "0.5"))
MEMORY_RECENCY_HALFLIFE_DAYS = float(os.getenv("MEMORY_RECENCY_HALFLIFE_DAYS", "7.0"))
# Bounded memory (forgetting) — keeps storage from growing without limit as HIRO
# learns autonomously. Episodes are transient fuel for consolidation; low-value,
# unused, self-learned memories fade out. User-taught facts and lessons are kept.
EPISODE_RETENTION = int(os.getenv("EPISODE_RETENTION", "200"))       # newest episodes to keep per user
FORGET_IMPORTANCE_FLOOR = float(os.getenv("FORGET_IMPORTANCE_FLOOR", "0.35"))
FORGET_UNUSED_DAYS = float(os.getenv("FORGET_UNUSED_DAYS", "30"))     # must be idle this long to be forgotten
# Dual-coded cognition (Phase 5): store an analogy/narrative alongside durable
# memories, and build a concept graph for associative recall.
ENABLE_NARRATIVE = os.getenv("ENABLE_NARRATIVE", "true").lower() == "true"

# --- Curiosity / self-learning engine ---
LEARN_TOPICS_PER_CYCLE = int(os.getenv("LEARN_TOPICS_PER_CYCLE", "10"))
# Self-learned facts weigh less than what the user explicitly teaches (importance 2.0).
SELF_LEARN_IMPORTANCE = float(os.getenv("SELF_LEARN_IMPORTANCE", "1.2"))
# Built-in scheduler: when on, workers auto-run a learning cycle per user once a
# day at LEARN_AT_HOUR:LEARN_AT_MINUTE (local time) — a cron-like daily trigger.
# Set LEARN_AUTO=false to disable. Requires a worker to be running at that time
# (the OS-level alternative is to cron `python -m scripts.learn`).
LEARN_AUTO = os.getenv("LEARN_AUTO", "true").lower() == "true"
LEARN_AT_HOUR = int(os.getenv("LEARN_AT_HOUR", "6"))
LEARN_AT_MINUTE = int(os.getenv("LEARN_AT_MINUTE", "0"))
# Self-propelled curiosity: after each chat HIRO queues topics it was fuzzy on, and
# studies them during idle time (no jobs) — a gentle trickle, at most one per interval.
IDLE_LEARN = os.getenv("IDLE_LEARN", "true").lower() == "true"
IDLE_LEARN_INTERVAL_SEC = int(os.getenv("IDLE_LEARN_INTERVAL_SEC", "180"))
# Intrinsic curiosity: even with an empty queue (no recent chats), HIRO probes its
# own knowledge frontier — concepts it knows shallowly — and studies them. Slower
# rhythm so it stays a background drift. This is what makes it self-propelled.
IDLE_FRONTIER = os.getenv("IDLE_FRONTIER", "true").lower() == "true"
IDLE_FRONTIER_INTERVAL_SEC = int(os.getenv("IDLE_FRONTIER_INTERVAL_SEC", "600"))
# Self-triggering consolidation ("sleep"): during idle time HIRO distills its own
# recent episodes into durable facts/lessons and decays the stale — no user needed.
CONSOLIDATE_AUTO = os.getenv("CONSOLIDATE_AUTO", "true").lower() == "true"
CONSOLIDATE_INTERVAL_SEC = int(os.getenv("CONSOLIDATE_INTERVAL_SEC", "900"))
# Skip storing a new fact whose embedding is within this cosine distance of an
# existing memory (near-duplicate) — keeps the store from bloating with repeats.
MEMORY_DEDUP_DISTANCE = float(os.getenv("MEMORY_DEDUP_DISTANCE", "0.05"))

# --- RAG knowledge layer (Phase 4) ---
KNOWLEDGE_CHUNK_SIZE = int(os.getenv("KNOWLEDGE_CHUNK_SIZE", "800"))      # chars per chunk
KNOWLEDGE_CHUNK_OVERLAP = int(os.getenv("KNOWLEDGE_CHUNK_OVERLAP", "120"))
KNOWLEDGE_TOP_K = int(os.getenv("KNOWLEDGE_TOP_K", "5"))
KNOWLEDGE_MAX_DISTANCE = float(os.getenv("KNOWLEDGE_MAX_DISTANCE", "0.75"))

# --- Context management (Day 7) ---
# When the running message history for a task exceeds this many messages, the
# oldest middle turns are summarized so the context window doesn't overflow.
CONTEXT_COMPACT_THRESHOLD = int(os.getenv("CONTEXT_COMPACT_THRESHOLD", "16"))
# How many of the most recent messages to keep verbatim when compacting.
CONTEXT_KEEP_RECENT = int(os.getenv("CONTEXT_KEEP_RECENT", "6"))

# --- Generation ---
MAX_TOKENS = 2048

# --- Latency: keep the local model warm ---
# Ollama unloads a model after this idle period; the next call then pays a slow
# cold-load (10-20s). "-1" pins it in memory indefinitely; "30m" is a gentler
# middle ground. Sent as the OLLAMA_KEEP_ALIVE env for the server, and also used
# by the worker's startup warmup ping so turn #1 isn't a cold start.
OLLAMA_KEEP_ALIVE = os.getenv("OLLAMA_KEEP_ALIVE", "30m")
# keep_alive is an Ollama extension; sending it to real OpenAI/Groq would 400.
# Auto-detect the common local-Ollama setup, overridable if you run Ollama elsewhere.
IS_OLLAMA = os.getenv(
    "IS_OLLAMA",
    "true" if ("11434" in BASE_URL or API_KEY == "ollama") else "false",
).lower() == "true"
# Fire a tiny generation on worker startup to load the model into memory ahead of
# the first real turn. Harmless if the server is down (best-effort, never raises).
WARMUP_ON_START = os.getenv("WARMUP_ON_START", "true").lower() == "true"

# --- Latency: tool-result cache ---
# Identical (tool, args) calls within the TTL return the cached result instead of
# re-hitting the network (web_search) or re-embedding + re-querying (knowledge_search).
# Scoped per user so one tenant never sees another's cached knowledge results.
TOOL_CACHE_ENABLED = os.getenv("TOOL_CACHE_ENABLED", "true").lower() == "true"
TOOL_CACHE_TTL_SEC = int(os.getenv("TOOL_CACHE_TTL_SEC", "300"))
TOOL_CACHE_MAX = int(os.getenv("TOOL_CACHE_MAX", "256"))

# --- Latency: parallel tool execution ---
# When the model requests several tools in one step, run the independent calls
# concurrently instead of one after another. Bounded so a burst can't spawn
# unlimited threads.
PARALLEL_TOOLS = os.getenv("PARALLEL_TOOLS", "true").lower() == "true"
PARALLEL_TOOLS_MAX = int(os.getenv("PARALLEL_TOOLS_MAX", "4"))

# --- Model router: hosted fallback for heavy cognitive passes (Phase 0) ---
# Normal chat turns always run locally. When HEAVY_ENABLED and a key is set, the
# heavier passes (reflection, consolidation, summarization) route to a hosted,
# higher-quality model instead — the provider-agnostic OpenAI-compatible way.
# With it off (default), everything runs locally and behavior is unchanged.
HEAVY_ENABLED = os.getenv("HEAVY_ENABLED", "false").lower() == "true"
HEAVY_BASE_URL = os.getenv("HEAVY_BASE_URL", "https://api.groq.com/openai/v1")
HEAVY_API_KEY = os.getenv("HEAVY_API_KEY", "")
HEAVY_MODEL = os.getenv("HEAVY_MODEL", "llama-3.3-70b-versatile")

# --- Auth (Phase 1) ---
# CHANGE JWT_SECRET in production. Tokens are signed with it.
JWT_SECRET = os.getenv("JWT_SECRET", "dev-secret-change-me")
JWT_ALG = "HS256"
ACCESS_TOKEN_TTL_MIN = int(os.getenv("ACCESS_TOKEN_TTL_MIN", "30"))
REFRESH_TOKEN_TTL_DAYS = int(os.getenv("REFRESH_TOKEN_TTL_DAYS", "14"))
# Stand-in user for the CLI (single local user) until real auth is wired to the CLI.
DEFAULT_USER_ID = os.getenv("DEFAULT_USER_ID", "00000000-0000-0000-0000-000000000000")
# Local single-user mode: no login/auth at all — everything runs as one local user.
# Perfect for a personal desktop-style deployment. Leave off for multi-user servers.
LOCAL_MODE = os.getenv("LOCAL_MODE", "false").lower() == "true"

# --- Rate limits (per user, per 60s window) ---
RL_MESSAGE_PER_MIN = int(os.getenv("RL_MESSAGE_PER_MIN", "30"))
RL_FEEDBACK_PER_MIN = int(os.getenv("RL_FEEDBACK_PER_MIN", "20"))
RL_UPLOAD_PER_MIN = int(os.getenv("RL_UPLOAD_PER_MIN", "10"))

# --- Infra endpoints (used from Phase 1 onward) ---
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
OBJECT_STORE_ENDPOINT = os.getenv("OBJECT_STORE_ENDPOINT", "http://localhost:9000")
OBJECT_STORE_ACCESS_KEY = os.getenv("OBJECT_STORE_ACCESS_KEY", "hiro")
OBJECT_STORE_SECRET_KEY = os.getenv("OBJECT_STORE_SECRET_KEY", "hiro-secret-key")
OBJECT_STORE_BUCKET = os.getenv("OBJECT_STORE_BUCKET", "hiro-documents")
