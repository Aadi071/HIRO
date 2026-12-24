"""Print the local user's concept graph (built during consolidation).

    python -m scripts.show_graph

Shows the entity->relation->entity edges HIRO has associated, which power
associative ("what's connected to this?") recall alongside vector search.
"""
from src.config import DEFAULT_USER_ID
from src.memory.store import get_memory


def main() -> None:
    mem = get_memory()
    if mem is None:
        print("Memory unavailable — is the DB running (docker compose up -d)?")
        return
    edges = mem.all_edges(DEFAULT_USER_ID)
    if not edges:
        print("No concept edges yet. Chat a bit, then run: python -m scripts.consolidate")
        return
    print(f"Concept graph ({len(edges)} edges, strongest first):")
    for src, rel, dst, weight in edges:
        print(f"  {src}  --{rel}-->  {dst}   (x{weight:g})")


if __name__ == "__main__":
    main()
