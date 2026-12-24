"""Web search tool — lets the agent answer questions about current information.

Uses Tavily (https://tavily.com), a search API built for LLM agents: it returns
clean, ranked snippets rather than raw HTML. Two things matter for an agent tool:

  1. Keep the returned payload SMALL. Every result you return goes back into the
     context window and is re-sent on every subsequent loop iteration — you pay
     for those tokens each turn. So we trim to the top results and short snippets.
  2. NEVER raise. External calls fail (network, bad key, rate limit). We catch
     everything and return an error string, which the loop hands to the model as
     a tool result it can reason about (and later, the circuit breaker on Day 4
     watches for these failures).
"""
def _client():
    """Create a Tavily client lazily so importing this module never needs a key."""
    from tavily import TavilyClient  # imported here so the dep is only needed if used

    from .. import config

    if not config.TAVILY_API_KEY:
        raise RuntimeError(
            "TAVILY_API_KEY is not set — add it to your .env to enable web search."
        )
    return TavilyClient(api_key=config.TAVILY_API_KEY)


def web_search(query: str, max_results: int = 5) -> str:
    """Search the web and return a compact, model-friendly summary of the results."""
    try:
        client = _client()
        resp = client.search(
            query=query,
            max_results=max_results,
            include_answer=True,  # Tavily's own one-line synthesis, if available
        )
    except Exception as e:
        return f"Error: web search failed: {e}"

    lines: list[str] = []

    answer = resp.get("answer")
    if answer:
        lines.append(f"Summary: {answer}")
        lines.append("")

    results = resp.get("results", [])
    if not results:
        return "No results found."

    lines.append("Sources:")
    for i, r in enumerate(results, 1):
        title = r.get("title", "(untitled)")
        url = r.get("url", "")
        # Trim each snippet so the payload stays cheap in tokens.
        snippet = (r.get("content", "") or "").strip().replace("\n", " ")
        if len(snippet) > 300:
            snippet = snippet[:300] + "…"
        lines.append(f"{i}. {title}\n   {url}\n   {snippet}")

    return "\n".join(lines)
