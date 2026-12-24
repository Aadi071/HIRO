from src.memory.summarizer import compact_messages


def _ac(cid):
    return {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {"id": cid, "type": "function", "function": {"name": "calculator", "arguments": "{}"}}
        ],
    }


def _tr(cid):
    return {"role": "tool", "tool_call_id": cid, "content": "42"}


def _history(pairs):
    msgs = [{"role": "system", "content": "sys"}, {"role": "user", "content": "goal"}]
    for i in range(pairs):
        msgs += [_ac(f"c{i}"), _tr(f"c{i}")]
    msgs.append({"role": "assistant", "content": "final"})
    return msgs


def test_no_compaction_below_threshold():
    msgs = _history(2)  # short
    out, did = compact_messages(msgs, lambda m: "S", threshold=16, keep_recent=6)
    assert did is False and out is msgs


def test_compaction_preserves_tool_pairing():
    msgs = _history(8)  # 19 messages
    out, did = compact_messages(msgs, lambda m: "SUMMARY", threshold=16, keep_recent=6)
    assert did is True
    assert len(out) < len(msgs)
    # structure: system, folded user (with summary), then assistant-led tail
    assert out[0]["role"] == "system"
    assert out[1]["role"] == "user" and "SUMMARY" in out[1]["content"]
    assert out[2]["role"] == "assistant"
    # every tool result has a matching preceding tool_call id
    open_ids = set()
    for m in out:
        if m["role"] == "assistant":
            for c in m.get("tool_calls", []):
                open_ids.add(c["id"])
        if m["role"] == "tool":
            assert m["tool_call_id"] in open_ids
    # never ends on an unanswered tool_calls turn
    assert not (out[-1]["role"] == "assistant" and out[-1].get("tool_calls"))
