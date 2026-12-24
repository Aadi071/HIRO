"""Run memory consolidation for the local (CLI) user.

    python -m scripts.consolidate

Reviews recent episodic memories, distills durable facts + lessons, and decays
stale ones. In the multi-user platform this runs per user as a scheduled worker
job; here it's a manual pass over the default user's memory.
"""
from src.config import DEFAULT_USER_ID
from src.memory.consolidation import consolidate
from src.memory.store import get_memory
from src.model_router import ModelRouter


def main() -> None:
    mem = get_memory()
    if mem is None:
        print("Memory unavailable — is the DB running (docker compose up -d)?")
        return
    client, model = ModelRouter().for_task("heavy")
    print("Consolidating recent episodes into durable memory…")
    result = consolidate(DEFAULT_USER_ID, client, model, mem)
    print(f"Stored {result['facts']} fact(s) and {result['lessons']} lesson(s); decayed stale ones.")


if __name__ == "__main__":
    main()
