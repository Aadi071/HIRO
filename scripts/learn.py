"""Run one self-learning cycle for the local user — HIRO teaches itself.

    python -m scripts.learn            # deep-dive the default number of topics
    python -m scripts.learn 5          # deep-dive 5 topics

Schedule it daily to make HIRO a self-improving learner:
  - Linux/macOS cron:   0 6 * * *  cd /path/to/agent && .venv/bin/python -m scripts.learn
  - Windows Task Scheduler: run  python -m scripts.learn  daily.

Each cycle picks topics (grounded in what you care about + a few novel ones),
studies what they mean / how they work / what they enable, and files the findings
into memory and the concept graph. Watch the growth in the 🧠 Brain view.
"""
import sys

from src.config import DEFAULT_USER_ID, LEARN_TOPICS_PER_CYCLE, TAVILY_API_KEY
from src.memory.curiosity import learn_cycle
from src.memory.store import get_memory
from src.model_router import ModelRouter


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else LEARN_TOPICS_PER_CYCLE
    mem = get_memory()
    if mem is None:
        print("Memory unavailable — is the DB running (docker compose up -d)?")
        return
    client, model = ModelRouter().for_task("heavy")
    search_fn = None
    if TAVILY_API_KEY:
        from src.tools.web_search import web_search

        search_fn = web_search

    print(f"🔍 HIRO is learning ({n} topics)… this takes a bit on a local model.")
    result = learn_cycle(DEFAULT_USER_ID, client, model, mem, n=n, search_fn=search_fn)
    print(f"\nLearned {result['facts']} new fact(s) across {len(result['topics'])} topic(s):")
    for t in result["topics"]:
        print(f"  • {t}")


if __name__ == "__main__":
    main()
