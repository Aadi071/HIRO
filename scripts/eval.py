"""HIRO cognition eval — does the memory actually retrieve the right things?

Runs against the live stack (DB + Ollama embeddings). Seeds a set of labeled facts
for a throwaway eval user, then checks that salience-weighted retrieval returns the
RELEVANT fact for each probe query. Reports precision@1 and precision@3.

    python -m scripts.eval

This is the seed of a real eval suite — extend it with reflection (does a stored
lesson change behavior?) and curiosity (fraction of self-learned facts judged
useful) as you go. Deterministic logic (salience scoring, parsing) is covered by
the pytest suite; this measures the parts that need a live model + DB.
"""
import uuid

from src.memory.store import get_memory

EVAL_USER = "eval-" + uuid.uuid4().hex[:8]

# (fact to store, probe query, substring that must appear in the top hit)
CASES = [
    ("The user writes backend services in Go.", "what language for the backend?", "go"),
    ("The user's project is a distributed job queue called Flowline.", "what am I building?", "flowline"),
    ("The user deploys on Fly.io.", "where do we deploy?", "fly"),
    ("The user prefers Neovim as their editor.", "which editor do I use?", "neovim"),
    ("The database is Postgres with pgvector.", "what database do we use?", "postgres"),
]


def main() -> None:
    mem = get_memory()
    if mem is None:
        print("Memory unavailable — is the DB running (docker compose up -d)?")
        return

    for fact, _q, _s in CASES:
        mem.write(fact, EVAL_USER, tier="semantic")

    p1 = p3 = 0
    print("Retrieval eval:\n")
    for fact, query, needle in CASES:
        hits = mem.retrieve(query, EVAL_USER, k=3, tier="semantic")
        top1 = bool(hits) and needle in hits[0].lower()
        top3 = any(needle in h.lower() for h in hits)
        p1 += top1
        p3 += top3
        mark = "✓" if top1 else ("~" if top3 else "✗")
        print(f"  {mark} {query!r} -> {hits[0] if hits else '(nothing)'}")

    n = len(CASES)
    print(f"\nprecision@1 = {p1}/{n} ({p1/n:.0%}) | precision@3 = {p3}/{n} ({p3/n:.0%})")
    print("(Cleanup: eval facts are stored under a throwaway user id and can be ignored.)")


if __name__ == "__main__":
    main()
