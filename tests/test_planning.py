import json
from threading import Event
from unittest.mock import Mock

import pytest

from ebsearch import llm, pipeline
from ebsearch.config import Config
from ebsearch.search.client import BilibiliSearchClient
from ebsearch.search.query import plan_questions

ROWS = [{"question": f"如何{q}？", "keyword": f"RAG {q}"}
        for q in ("切分", "检索", "评估", "部署", "生成", "微调")]


def test_question_limit_and_dedup():
    complete = Mock(return_value=json.dumps([None, ROWS[0], *ROWS]))
    plan = plan_questions("RAG", complete)
    complete.assert_called_once()
    assert list(plan) == [r["keyword"] for r in ROWS[:5]]


def test_search_provenance_drives_coverage_after_dedup(monkeypatch):
    monkeypatch.setenv("EBS_QUERY_PLAN", "1")
    assert Config.from_env().query_plan
    cfg = Config(max_videos=2, llm_api_key="test", candidate_pages=1,
                 query_plan=True, query_expand=True)
    requests = []

    def search(client, plan, page):
        client._throttle = 0
        requests.append(plan.keyword)
        ids = {"RAG": "ABC", "RAG 切分": "AB", "RAG 检索": "A", "RAG 评估": "CD"}
        return [dict(bvid=bv, title="RAG " + bv, duration="15:00", hit_columns=["title"],
                     play=20 if bv == "D" else 30000) for bv in ids[plan.keyword]]

    def complete(system, user, **kwargs):
        assert kwargs["model"] == cfg.rerank_model
        assert kwargs["max_tokens"] == 1024
        assert llm._RERANK_NUDGE in system and "JSON 数组" in system
        kwargs["usage"].update(input_tokens=100, output_tokens=50)
        return json.dumps(ROWS[:3])

    chat = Mock(side_effect=complete)
    monkeypatch.setattr(llm, "chat", chat)
    monkeypatch.setattr(BilibiliSearchClient, "_search_page", search)
    monkeypatch.setattr(pipeline, "summarize_selected", Mock(return_value=[]))
    result = pipeline.research("RAG", cfg)
    chat.assert_called_once()
    assert requests == ["RAG", "RAG 切分", "RAG 检索", "RAG 评估"]
    assert result.n_candidates == 4
    assert [s["bvid"] for s in result.stages["selected"]] == ["A", "C"]
    assert result.stages["questions"] == [r["question"] for r in ROWS[:3]]
    assert result.report.cost["planning"]["calls"] == 1
    assert "规划 model=deepseek-v4-flash calls=1 input_tokens=100 output_tokens=50" in result.markdown


@pytest.mark.parametrize("reply", ["bad json", json.dumps(ROWS[:2]), OSError("offline")])
def test_planner_fallback_does_not_retry_expansion(monkeypatch, reply):
    chat = Mock(side_effect=[reply])
    monkeypatch.setattr(llm, "chat", chat)
    search = Mock(return_value=[])
    monkeypatch.setattr(BilibiliSearchClient, "run_plans", search)
    cfg = Config(query_plan=True, query_expand=True, llm_api_key="test")
    result = pipeline.research("RAG", cfg)
    assert len(search.call_args.args[0]) == 1
    assert result.stages["questions"] == []
    assert chat.call_count == result.report.cost["planning"]["calls"] == 1


def test_no_key_or_cancelled(monkeypatch):
    cancel = Event()
    chat = Mock(side_effect=lambda *a, **kw: cancel.set())
    search = Mock(return_value=[])
    monkeypatch.setattr(llm, "chat", chat)
    monkeypatch.setattr(BilibiliSearchClient, "search_topic", search)
    cfg = Config(query_plan=True)
    assert pipeline.research("RAG", cfg).report.cost["planning"]["calls"] == 0
    cfg.llm_api_key = "test"
    assert pipeline.research("RAG", cfg, cancel_event=cancel).stages["cancelled"]
    chat.assert_called_once()
    search.assert_called_once()
