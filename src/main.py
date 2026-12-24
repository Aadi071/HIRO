"""CLI entrypoint. A simple REPL so you can talk to the agent from the terminal.

Run from the `agent/` directory (with Ollama running):

    python -m src.main

Each task runs independently (fresh short-term memory) — long-term memory across
tasks arrives on Day 5-6 of the build plan.
"""
from openai import APIConnectionError, APIError

from .agent import Agent

# Small ANSI colors for readable output; harmless if the terminal ignores them.
DIM = "\033[2m"
CYAN = "\033[36m"
YELLOW = "\033[33m"
RED = "\033[31m"
RESET = "\033[0m"


def print_event(kind: str, text: str) -> None:
    if kind == "tool_call":
        print(f"{CYAN}  → calling tool: {text}{RESET}")
    elif kind == "tool_result":
        print(f"{DIM}  ← result: {text}{RESET}")
    elif kind == "assistant_text":
        print(f"{DIM}  … {text}{RESET}")
    elif kind == "memory":
        print(f"{YELLOW}  ◆ memory: {text}{RESET}")
    elif kind == "stop":
        print(f"{YELLOW}  ! {text}{RESET}")


def main() -> None:
    print("Agent ready. Type a question, or 'quit' to exit.\n")
    agent = Agent(on_event=print_event)

    while True:
        try:
            goal = input("you › ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nbye")
            return
        if goal.lower() in {"quit", "exit", "q"}:
            print("bye")
            return
        if not goal:
            continue

        # Graceful failure: a down server or API error prints a clean message
        # and keeps the REPL alive instead of crashing with a traceback.
        try:
            answer = agent.run(goal)
            print(f"\nagent › {answer}\n")
        except APIConnectionError:
            print(
                f"{RED}  ! Could not reach the model server. "
                f"Is Ollama running? Start it with 'ollama serve' and make sure "
                f"you've pulled the model ('ollama pull qwen3:8b').{RESET}\n"
            )
        except APIError as e:
            print(f"{RED}  ! API error: {e}{RESET}\n")


if __name__ == "__main__":
    main()
