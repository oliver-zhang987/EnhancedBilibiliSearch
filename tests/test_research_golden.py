"""Synthetic offline replay through the real search parser, selection, fan-out and report."""
import json
import re
import urllib.request
from collections import Counter
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest

from ebsearch import llm, pipeline
from ebsearch.config import Config
from ebsearch.citation_eval import evaluate
from ebsearch.search.client import BilibiliSearchClient
from ebsearch.summarize import fanout

A, B = "BV_SYNTH_LOOKUP", "BV_SYNTH_INDEX"
EXPECTED = {A: [12, 145], B: [320, 755]}
BASE = "https://www.bilibili.com/video/"


@pytest.fixture
def recording():
    path = Path(__file__).parent / "fixtures" / "rag_research.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("rerank", [False, True])
@pytest.mark.parametrize("compress", [False, True])
@pytest.mark.parametrize("plan", [False, True])
def test_research_golden(monkeypatch, recording, rerank, compress, plan):
    def no_network(*args, **kwargs):
        pytest.fail("unrecorded request")

    monkeypatch.setattr(urllib.request, "urlopen", no_network)
    monkeypatch.setattr(BilibiliSearchClient, "_mixin", lambda self: "fixture")
    search = Mock(return_value=recording["search"])
    monkeypatch.setattr(BilibiliSearchClient, "_get_json", search)

    def subtitles(bvid):
        return [{"start": 0, "end": 1, "text": bvid}], {"id": bvid}, "human"

    fetch = Mock(side_effect=subtitles)
    monkeypatch.setattr(BilibiliSearchClient, "fetch_subtitle", fetch)
    post = Mock(side_effect=lambda url, body, key: {"job_id": body["media"]["id"]})
    get = Mock(side_effect=lambda url, key: recording["jobs"][url.rsplit("/", 1)[1]])
    monkeypatch.setattr(fanout, "_post", post)
    monkeypatch.setattr(fanout, "_get", get)
    monkeypatch.setattr(fanout, "time", Mock(time=Mock(side_effect=range(10))))
    responses = [recording["classification"], json.dumps(recording["synthesis"])]
    if rerank:
        responses.insert(0, json.dumps(recording["rerank"]))
    run_plans = BilibiliSearchClient.run_plans

    def unthrottled(client, plans):
        client._throttle = 0
        return run_plans(client, plans)

    if plan:
        responses.insert(0, json.dumps(recording["plan"]))
        monkeypatch.setattr(BilibiliSearchClient, "run_plans", unthrottled)
    chat = Mock(side_effect=responses)
    monkeypatch.setattr(llm, "chat", chat)
    cfg = Config(candidate_pages=1, max_videos=2, llm_api_key="fixture", allow_llm_rerank=rerank)
    cfg.query_plan = plan
    cfg.compress_evidence = compress
    result = pipeline.research(recording["topic"], cfg)

    queries = [parse_qs(urlsplit(c.args[0]).query) for c in search.call_args_list]
    keywords = [p["keyword"] for p in recording["plan"]] if plan else []
    assert [q["keyword"][0] for q in queries] == [recording["topic"], *keywords]
    query = queries[0]
    assert query["keyword"] == [recording["topic"]]
    assert query["duration"] == ["2"] and "w_rid" in query
    assert (result.n_candidates, result.n_selected, result.n_summarized) == (7, 2, 2)
    assert [s["bvid"] for s in result.stages["selected"]] == [A, B]
    assert result.stages["selected"][0]["title"] == "卡片箱里的RAG！"
    # Each selected BV exactly once, regardless of completion order. No ASR.
    assert sorted(c.args[0] for c in fetch.call_args_list) == sorted(EXPECTED)
    assert sorted((c.args[1]["type"], c.args[1]["media"]["id"]) for c in post.call_args_list) == [
        ("transcript", bv) for bv in sorted(EXPECTED)]
    assert get.call_count == 2
    models = [c.kwargs["model"] for c in chat.call_args_list]
    assert models == [cfg.rerank_model] * (1 + int(rerank) + int(plan)) + [cfg.synth_model]
    if rerank:
        # Assert the full prefilter result *before* the cap hides lower ranks.
        rerank_prompt = chat.call_args_list[int(plan)].args[1]
        survivors = [line.split(" | ")[2] for line in rerank_prompt.splitlines()
                     if re.match(r"^\[\d+\] ", line)]
        rows = recording["search"]["data"]["result"]
        assert survivors == ["卡片箱里的RAG！", rows[5]["title"], rows[6]["title"]]
    prompt = chat.call_args.args[1]
    pack = json.loads(next(line for line in prompt.splitlines() if line.startswith('{"topic":')))
    assert [(v["n"], v["bvid"], [ch["start_sec"] for ch in v["chapters"]])
            for v in pack["videos"]] == [(1, A, EXPECTED[A]), (2, B, EXPECTED[B])]

    report, md = result.report, result.markdown
    assert ("planning" in report.cost) == plan
    if plan:
        assert report.cost["planning"]["calls"] == 1
    metrics = evaluate(report, pack)
    assert metrics.passed, metrics.issues
    assert metrics.citation_recall == metrics.citation_precision == 1
    assert metrics.unsupported_claims == metrics.uncited_strong_claims == 0
    assert report.report_type == "how_to" and "## 操作步骤" in md
    assert report.cost["calls"] == 1 and report.cost["summaries_reused"] == 1
    assert "复用 1 条，节省约 ¥0.0032" in md
    assert [(s["bvid"], s["url"]) for s in report.sources] == [(A, BASE + A), (B, BASE + B)]
    assert [s["bvid"] for s in report.watch_list] == [A, B]
    assert report.themes[0]["video_bvids"] == [B]
    assert {v["bvid"]: [t["start_sec"] for t in v["timestamps"]]
            for v in report.per_video} == EXPECTED
    steps = [(s["bvid"], s["start_sec"]) for s in report.steps]
    assert steps == [(B, 320), (A, 145), (B, 755)]
    for step in report.steps:
        n = int(re.search(r"\[(\d+)\]", step["detail"])[1])
        assert report.sources[n - 1]["bvid"] == step["bvid"]
        assert step["start_sec"] in EXPECTED[step["bvid"]]

    # Verify every rendered citation and timestamp, including multiplicity.
    citations = re.findall(r"\[\[(\d+)\]\]\(([^)]+)\)", md)
    assert citations == [(str(n), BASE + [A, B][n - 1]) for n in [1, 2, 2, 1, 2, 2]]
    assert len(re.findall(r"\[\d+\]", md)) == len(citations)
    links = re.findall(r"https://www\.bilibili\.com/video/(BV\w+)\?t=(\d+)", md)
    chapters = [(bv, sec) for bv, times in EXPECTED.items() for sec in times]
    assert Counter((bv, int(sec)) for bv, sec in links) == Counter(steps + chapters)
