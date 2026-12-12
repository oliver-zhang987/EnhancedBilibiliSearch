"""Offline cancellation boundaries, including requests already sent."""
from threading import Event
from unittest.mock import Mock

import pytest

from ebsearch import llm, pipeline
from ebsearch.config import Config
from ebsearch.models import ScoredHit, VideoSummary
from ebsearch.summarize import fanout
from tests.conftest import make_hit


def test_cancel_while_fetching_subtitles_skips_submit_and_queue(monkeypatch):
    cancel = Event()
    hits = [ScoredHit(make_hit(bvid=str(i))) for i in range(3)]
    client = Mock()

    def fetch(bvid):
        if bvid == "1":
            cancel.set()
        return [{"text": "字幕"}], {"id": bvid}, "human"

    client.fetch_subtitle.side_effect = fetch
    post = Mock(return_value={"job_id": "j"})
    monkeypatch.setattr(fanout, "_post", post)
    monkeypatch.setattr(fanout, "_get", Mock(return_value={
        "status": "done", "result": {"summary": {"tldr": "完成"}}}))
    monkeypatch.setattr(fanout, "time", Mock(time=lambda: 1))
    out = fanout.summarize_selected(hits, Config(), client=client, cancel_event=cancel,
                                    submit_workers=1)
    assert client.fetch_subtitle.call_count == 2
    post.assert_called_once()
    assert out[0].ok and out[0].summary["tldr"] == "完成"
    assert [s.error for s in out[1:]] == ["cancelled", "cancelled"]


@pytest.mark.parametrize("stage", [
    "queued", "search", "select", "summaries", "classifier", "single", "fallback", "late",
])
def test_cancel_pipeline_at_cost_boundaries(monkeypatch, stage):
    cancel = Event()
    cfg = Config(llm_api_key="test")
    if stage == "fallback":
        cfg.synth_base_url = "https://example.invalid"
    client = Mock()
    hit = make_hit()
    client.search_topic.return_value = [hit]
    factory = Mock(return_value=client)
    monkeypatch.setattr(pipeline, "BilibiliSearchClient", factory)
    summary = VideoSummary(hit.bvid, ok=True, summary={
        "key_points": ["证据"], "chapters": [{"start": 42, "title": "片段"}]})
    submit = Mock(return_value=[summary])
    synth = Mock(wraps=pipeline.synthesize)
    monkeypatch.setattr(pipeline, "summarize_selected", submit)
    monkeypatch.setattr(pipeline, "synthesize", synth)

    def log(line):
        if (stage in ("search", "select") and line.startswith(stage + ":") or
                stage == "summaries" and line.startswith("summarize:")):
            cancel.set()

    def chat(system, user, **kwargs):
        if kwargs["model"] == cfg.rerank_model:
            if stage == "classifier":
                cancel.set()
            return "general"
        cancel.set()
        if stage in ("single", "fallback"):
            raise OSError("primary failed")
        return '{"overview":"完成"}'

    calls = Mock(side_effect=chat)
    monkeypatch.setattr(llm, "chat", calls)
    if stage == "queued":
        cancel.set()
    res = pipeline.research("RAG", cfg, cancel_event=cancel, logger=log)
    if stage == "queued":
        factory.assert_not_called()
    assert calls.call_count == {"classifier": 1, "single": 2, "fallback": 2, "late": 2}.get(stage, 0)
    assert res.stages["cancelled"] == (stage != "late")
    if stage not in ("single", "fallback", "late"):
        synth.assert_not_called()
    if stage in ("queued", "search", "select"):
        submit.assert_not_called()
        assert res.n_summarized == 0
    elif stage == "late":
        assert res.report.overview == "完成"
    else:
        assert res.n_summarized == 1
        assert res.report.cost["calls"] == 0 and "error" not in res.report.cost
        assert "证据" in res.markdown and f"{hit.bvid}?t=42" in res.markdown
