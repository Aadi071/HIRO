"""Day 5 acceptance test — verify the vector store in isolation.

Prereqs: the DB is up (`docker compose up -d`) and the embedding model is pulled
(`ollama pull nomic-embed-text`). Run from the agent/ directory:

    python -m scripts.test_memory

It writes a few facts, then queries with an unrelated phrasing and checks that the
semantically-closest fact comes back first — proving embeddings + cosine search
work before any of it is wired into the agent.
"""
from src.config import DEFAULT_USER_ID
from src.memory.store import get_memory

FACTS = [
    "The user's name is Anty.",
    "The user prefers writing backend code in Go.",
    "The user is building a distributed job queue.",
    "The user's favourite editor is Neovim.",
    "The user lives in the IST timezone.",
]


def main() -> None:
    mem = get_memory()
    if mem is None:
        print("Memory is unavailable — is the DB running (docker compose up -d)?")
        return

    print("Writing test memories...")
    for f in FACTS:
        mem.write(f, DEFAULT_USER_ID)

    query = "what language does the user like to program in?"
    print(f"\nQuery: {query!r}\n")
    results = mem.retrieve(query, DEFAULT_USER_ID, k=3)

    if not results:
        print("No results — check the embedding model is pulled and EMBED_DIM matches.")
        return

    print("Top matches (most relevant first):")
    for i, r in enumerate(results, 1):
        print(f"  {i}. {r}")

    top = results[0].lower()
    print()
    if "go" in top:
        print("PASS — the language-preference memory ranked first.")
    else:
        print("Hmm — expected the Go preference on top. Check the embedding model.")


if __name__ == "__main__":
    main()
