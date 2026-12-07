"""Persistent multi-turn conversation context."""

import threading
import types

from kairos.conversation import ConversationStore
from kairos.main import KairosEngine

from pathlib import Path


def _store(tmp_path: Path):
    return ConversationStore(tmp_path / "conversations.db")


def _fake_engine(tmp_path: Path, seen: list):
    eng = types.SimpleNamespace()
    eng.conversations = _store(tmp_path)
    eng.conversation_id = eng.conversations.create()
    eng._chat_local = threading.local()
    eng._in_chat = False
    eng.config = {"agent": {}}
    eng.attach_context = lambda paths: ("", [])
    eng._build_user_content = lambda prompt, context: prompt
    eng.list_providers = lambda: []
    eng._graph_cfg = lambda: {"use_in_chat": False, "use_in_tools": False}
    eng.spawn_graph_extract = lambda *a, **k: None
    eng.record_error = lambda *a, **k: None
    eng.ask_llm = lambda prompt, **k: f"degraded:{prompt}"

    def tool_loop(conv, progress=None):
        seen.append(conv)
        return f"answer:{conv}"

    eng._tool_loop = tool_loop
    return eng


def test_store_context_order_and_channels(tmp_path):
    store = _store(tmp_path)
    cid = store.create("First")
    store.append(cid, "user", "my name is RC")
    store.append(cid, "assistant", "Noted.")
    text = store.context_text(cid)
    assert text.index("USER: my name is RC") < text.index("ASSISTANT: Noted.")
    assert store.latest() == cid
    assert store.get(cid)["title"] == "First"

    channel = store.for_channel("telegram:42", "Telegram")
    assert store.for_channel("telegram:42") == channel
    assert channel != cid
    store.delete(cid)
    assert store.get(cid) is None
    assert store.messages(channel) == []


def test_chat_second_turn_includes_first_turn(tmp_path):
    seen = []
    eng = _fake_engine(tmp_path, seen)
    assert KairosEngine.chat(eng, "my name is RC").startswith("answer:")
    second = KairosEngine.chat(eng, "what is my name?")
    assert second.startswith("answer:")
    assert len(seen) == 2
    assert "CONVERSATION SO FAR" not in seen[0]
    assert "CONVERSATION SO FAR" in seen[1]
    assert "USER: my name is RC" in seen[1]
    assert "ASSISTANT: answer:my name is RC" in seen[1]
    assert [m["role"] for m in eng.conversations.messages(eng.conversation_id)] == [
        "user", "assistant", "user", "assistant"]


def test_conversation_compaction_preserves_summary(tmp_path):
    store = ConversationStore(tmp_path / "c.db", max_turns=2, max_chars=120)
    cid = store.create()
    for i in range(8):
        store.append(cid, "user", f"user message {i} " + ("x" * 40))
        store.append(cid, "assistant", f"answer {i} " + ("y" * 40))
    assert store.needs_summary(cid)
    summary = store.compact(cid, lambda text: "Summary: earlier decisions kept.",
                            keep_messages=4)
    assert "Summary" in summary
    ctx = store.context_text(cid)
    assert "SUMMARY OF EARLIER CONVERSATION" in ctx
    assert "user message 7" in ctx
    assert "user message 0" not in ctx


def test_new_and_forget_conversation_reset_context(tmp_path):
    seen = []
    eng = _fake_engine(tmp_path, seen)
    KairosEngine.chat(eng, "remember this")
    old = eng.conversation_id
    new = KairosEngine.new_conversation(eng)
    assert new != old
    KairosEngine.chat(eng, "fresh start")
    assert "CONVERSATION SO FAR" not in seen[-1]
    KairosEngine.forget_conversation(eng)
    assert KairosEngine.conversation_messages(eng) == []
