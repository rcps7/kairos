"""RAG citations are included in the model context."""

import types

from kairos.main import KairosEngine


class _Knowledge:
    def recall(self, query, limit=8):
        return [{"kind": "document", "id": "d1", "text": "A useful fact.",
                 "title": "Source page", "url": "https://example.test/fact",
                 "source": "library"}]


def test_build_user_content_includes_citation():
    eng = types.SimpleNamespace()
    eng.knowledge = _Knowledge()
    eng.config = {"rag": {"rerank": False, "top_k": 6}}
    eng._graph_cfg = lambda: {"enabled": False}
    text = KairosEngine._build_user_content(eng, "what is the fact?", "")
    assert "A useful fact." in text
    assert "citation: Source page <https://example.test/fact>" in text
