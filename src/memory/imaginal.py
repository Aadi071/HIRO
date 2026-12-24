"""The 'imaginal path' of dual-coded cognition — text form.

Two encoders, both single guarded LLM calls:
  - encode_narrative: a vivid one-line analogy/image for a memory (dual-coding:
    a concept stored as words AND imagery is recalled and explained better).
  - extract_triples: entity-relation-entity triples from text, to build a concept
    graph for associative ("what's connected to this?") recall.

The visual half (generated diagrams / image embeddings) is deliberately deferred:
it needs a multimodal model. These text encoders capture the core benefit now.
"""
import json

_NARRATIVE_SYSTEM = (
    "Give ONE short, vivid analogy or mental image (max 20 words) that makes the following "
    "idea memorable and easy to explain. Reply with just the analogy, no preamble. "
    "If an analogy doesn't fit, reply exactly: NONE"
)

_TRIPLES_SYSTEM = (
    "Extract the key concept relationships from the text as a JSON array of "
    '[subject, relation, object] string triples, e.g. [["circuit breaker","protects","service"]]. '
    "Keep entities short (1-3 words). Reply ONLY with the JSON array; use [] if none."
)


def encode_narrative(client, model: str, content: str) -> str | None:
    """Return a one-line analogy for a memory, or None."""
    try:
        resp = client.chat.completions.create(
            model=model,
            max_tokens=60,
            messages=[
                {"role": "system", "content": _NARRATIVE_SYSTEM},
                {"role": "user", "content": content},
            ],
        )
        text = (resp.choices[0].message.content or "").strip().strip('"').strip()
    except Exception:
        return None
    if not text or text.upper().startswith("NONE"):
        return None
    return text.splitlines()[0].strip() or None


def extract_triples(client, model: str, text: str) -> list[list[str]]:
    """Return [[subject, relation, object], ...] concept triples from text."""
    try:
        resp = client.chat.completions.create(
            model=model,
            max_tokens=400,
            messages=[
                {"role": "system", "content": _TRIPLES_SYSTEM},
                {"role": "user", "content": text},
            ],
        )
        raw = (resp.choices[0].message.content or "").strip()
    except Exception:
        return []
    return _parse_triples(raw)


_DIAGRAM_SYSTEM = (
    "Draw a tiny Mermaid flowchart that captures the structure of this idea. "
    "Reply with ONLY the mermaid code starting with 'graph TD' or 'flowchart TD' "
    "(3-6 nodes max), no fences, no prose. If a diagram doesn't fit, reply exactly: NONE"
)


def encode_diagram(client, model: str, content: str) -> str | None:
    """Generate a small Mermaid diagram for a concept (visual dual-coding), or None."""
    try:
        resp = client.chat.completions.create(
            model=model,
            max_tokens=200,
            messages=[
                {"role": "system", "content": _DIAGRAM_SYSTEM},
                {"role": "user", "content": content},
            ],
        )
        return _parse_diagram((resp.choices[0].message.content or "").strip())
    except Exception:
        return None


def _parse_diagram(raw: str) -> str | None:
    if not raw or raw.strip().upper().startswith("NONE"):
        return None
    text = raw.replace("```mermaid", "").replace("```", "").strip()
    low = text.lower()
    if "graph " in low or "flowchart " in low:
        # keep from the first graph/flowchart declaration
        for kw in ("flowchart", "graph"):
            i = low.find(kw)
            if i != -1:
                return text[i:].strip()
    return None


def _parse_triples(raw: str) -> list[list[str]]:
    start, end = raw.find("["), raw.rfind("]")
    if start == -1 or end == -1 or end < start:
        return []
    try:
        data = json.loads(raw[start : end + 1])
    except json.JSONDecodeError:
        return []
    triples = []
    for item in data:
        if isinstance(item, (list, tuple)) and len(item) == 3:
            s, r, o = (str(x).strip() for x in item)
            if s and r and o:
                triples.append([s, r, o])
    return triples
