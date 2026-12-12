"""Check the videoSummary jobs contract shared by CLI, MCP and the Web pipeline."""
import asyncio
from unittest.mock import Mock

import pytest

from ebsearch import cli, llm, mcp_server, pipeline
from ebsearch.config import Config
from ebsearch.summarize import fanout
from tests.conftest import make_hit


def _done(*, cached, amount=0.012345, currency="CNY"):
    return {"status": "done", "from_cache": cached, "result": {
        "summary": {"tldr": "检索后再生成", "key_points": ["检索"]},
        "cost": {"estimate": {"amount": amount, "currency": currency}},
    }}


@pytest.fixture
def backend(monkeypatch):
    search = Mock()
    search.search_topic.return_value = [make_hit()]
    search.fetch_subtitle.return_value = (
        [{"text": "检索"}], {"id": make_hit().bvid, "platform": "bilibili"}, "human")
    monkeypatch.setattr(pipeline, "BilibiliSearchClient", Mock(return_value=search))
    monkeypatch.setattr(llm, "chat", Mock(return_value='{"overview":"检索[1]"}'))
    post = Mock(return_value={"job_id": "j"})
    get = Mock()
    monkeypatch.setattr(fanout, "_post", post)
    monkeypatch.setattr(fanout, "_get", get)
    monkeypatch.setattr(fanout, "time", Mock(time=lambda: 1))
    return search, post, get


def test_cli_then_mcp_use_same_backend_cache_inputs(backend, monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(Config, "from_env", lambda: Config(backend_url="https://backend.invalid"))
    _, post, get = backend
    get.side_effect = [_done(cached=False), _done(cached=True)]
    assert cli.main(["RAG 教程", "--quiet"]) == 0
    assert "复用" not in capsys.readouterr().out
    note = asyncio.run(mcp_server.research_bilibili_topic("RAG 原理"))
    assert "摘要复用 1 条，节省约 ¥0.012345" in note
    first, second = post.call_args_list
    assert first == second
    url, payload, _ = first.args
    assert url == "https://backend.invalid/api/jobs"
    assert payload["type"] == "transcript" and payload["media"]["id"] == make_hit().bvid
    assert payload["segments"] == [{"text": "检索"}]
    assert llm.chat.call_count == 2  # synthesis remains topic-specific


@pytest.mark.parametrize("second,expected", [
    (_done(cached=True), 0.02469),
    (_done(cached=True, amount=None), None),
    (_done(cached=True, amount=-1), None),
    (_done(cached=True, currency="USD"), None),
])
def test_only_total_confirmed_cny_savings(backend, second, expected):
    search, _, get = backend
    search.search_topic.return_value.append(make_hit(bvid="BV1bbbbbbbbb"))
    get.side_effect = [_done(cached=True), second]
    result = pipeline.research("RAG", Config())
    assert result.report.cost["summaries_reused"] == 2
    assert result.report.cost.get("saved_cny") == expected
    assert ("节省约" in result.markdown) == (expected is not None)
