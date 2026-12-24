"""Model router — send each call to the right model for the job.

HIRO uses local Ollama for everything by default (free, private, fast enough for
chat). But some passes benefit from a stronger model: reflection ("what did I do
wrong?"), memory consolidation, and history summarization all reward better
reasoning. The router lets those "heavy" passes optionally go to a hosted model
while normal chat stays local — without any caller needing to know the details.

Task classes:
  - "chat"  : the agent loop's turns            -> always local
  - "heavy" : reflection / consolidation / summ -> hosted if configured, else local
  Embeddings always run locally (cheap, and keeps the vector space consistent).

With HEAVY_ENABLED off (default), every task resolves to the local model, so
behavior is identical to before — the fallback is purely additive.
"""
from openai import OpenAI

from . import config


class ModelRouter:
    def __init__(self) -> None:
        self.local = OpenAI(base_url=config.BASE_URL, api_key=config.API_KEY)
        self.local_model = config.MODEL

        self.heavy = None
        self.heavy_model = config.HEAVY_MODEL
        # Only build the hosted client if explicitly enabled AND a key is present,
        # so a stray HEAVY_ENABLED=true without a key safely falls back to local.
        if config.HEAVY_ENABLED and config.HEAVY_API_KEY:
            self.heavy = OpenAI(base_url=config.HEAVY_BASE_URL, api_key=config.HEAVY_API_KEY)

    def for_task(self, task: str = "chat") -> tuple[OpenAI, str]:
        """Return (client, model_name) for a task class."""
        if task == "heavy" and self.heavy is not None:
            return self.heavy, self.heavy_model
        return self.local, self.local_model

    def embed_client(self) -> tuple[OpenAI, str]:
        """Embeddings always run locally."""
        return self.local, config.EMBED_MODEL

    def warmup(self) -> bool:
        """Load the local chat model into memory ahead of the first real turn.

        Ollama unloads an idle model, so the first request after a pause pays a
        slow cold-load. A tiny generation on startup pays that cost once, up front,
        and `keep_alive` pins the model in memory afterwards. Best-effort: if the
        server isn't up yet this quietly returns False rather than raising.
        """
        if not config.IS_OLLAMA:
            return False  # nothing to warm on a hosted endpoint
        try:
            self.local.chat.completions.create(
                model=self.local_model,
                max_tokens=1,
                messages=[{"role": "user", "content": "ok"}],
                extra_body={"keep_alive": config.OLLAMA_KEEP_ALIVE},
            )
            return True
        except Exception:
            return False

    @property
    def heavy_enabled(self) -> bool:
        return self.heavy is not None
