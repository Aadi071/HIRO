"""Contradiction detection — flag when a new fact conflicts with an existing one.

A single guarded yes/no LLM call. Used when the user teaches a fact: if it clashes
with something HIRO already believes, we surface the conflict so the user can decide,
rather than silently storing two contradictory memories.
"""
_SYSTEM = (
    "Do these two statements about the same subject directly contradict each other? "
    "Answer with only YES or NO."
)


def check_contradiction(client, model: str, a: str, b: str) -> bool:
    try:
        resp = client.chat.completions.create(
            model=model,
            max_tokens=5,
            messages=[
                {"role": "system", "content": _SYSTEM},
                {"role": "user", "content": f"1) {a}\n2) {b}"},
            ],
        )
        return (resp.choices[0].message.content or "").strip().upper().startswith("YES")
    except Exception:
        return False
