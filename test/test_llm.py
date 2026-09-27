import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import llm  # noqa: E402


def _client_stub(payload: str):
    client = MagicMock()
    resp = MagicMock()
    resp.choices = [MagicMock(message=MagicMock(content=payload))]
    client.chat.completions.create.return_value = resp
    return client


GOOD = '{"total": 15, "earned": 9, "items": [{"item": "M1", "score": 3, "full": 3, "comment": "ok"}], "overall_comment": "不错"}'


def test_grade_text_parses(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "k")
    with patch.object(llm, "_make_client", return_value=_client_stub(GOOD)):
        r = llm.grade_text("3.1.1", "我的答案")
    assert r["earned"] == 9 and r["items"][0]["item"] == "M1"


def test_grade_text_partial_prompt_has_max_points(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "k")
    client = _client_stub(GOOD)
    with patch.object(llm, "_make_client", return_value=client):
        llm.grade_text_partial("2.1.1", "规范内容", max_points=5)
    prompt = client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
    assert "满分 5 分" in prompt and "2.1.1" in prompt


def test_not_configured(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(llm.LLMNotConfigured):
        llm.grade_text("3.1.1", "x")


def test_bad_response_raises(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "k")
    with patch.object(llm, "_make_client", return_value=_client_stub("乱七八糟不是json")):
        with pytest.raises(llm.LLMError):
            llm.grade_text("3.1.1", "x")
