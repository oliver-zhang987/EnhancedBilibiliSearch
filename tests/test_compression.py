import json
from pathlib import Path
from unittest.mock import Mock

from ebsearch import llm
from ebsearch.citation_eval import evaluate
from ebsearch.compare import compare
from ebsearch.config import Config
from ebsearch.models import TopicReport
from ebsearch.synthesize.compress import compress_evidence
from ebsearch.synthesize.report import build_evidence, synthesize

FIXTURE = Path(__file__).parent / "fixtures" / "rag_research.json"
POINT = "向量检索适合召回语义相关的片段。"


def summaries():
    return {bv: {"summary": {
        "key_points": ["无关介绍"] * 5 + ["检索 10 条" if bv == "BV1" else "检索 100 条"],
        "keywords": ["向量检索", "回答生成"],
        "chapters": [
            {"start": i * 10, "title": title, "bullets": [POINT] if i == 5 else []}
            for i, title in enumerate(["开场", "前言", "介绍", "原理", "切分", "向量检索", "回答生成"])
        ],
    }} for bv in ("BV1", "BV2")}


def test_compression_preserves_shared_owners_and_timed_judge():
    full = build_evidence("检索", summaries())
    pack = compress_evidence(full, ["如何切分？", "如何向量检索？", "如何回答生成？"])
    assert len(full["videos"][0]["chapters"]) == 7
    for v in pack["videos"]:
        assert [c["start_sec"] for c in v["chapters"]] == [40, 50, 60]
    assert pack["videos"][0]["key_points"] == ["检索 10 条"]
    assert pack["videos"][1]["key_points"] == ["检索 100 条"]
    assert {"text": POINT, "sources": [[1, 50], [2, 50]]} in pack["shared"]
    assert json.dumps(pack, ensure_ascii=False).count(POINT) == 1
    report = TopicReport("检索", sources=[{"bvid": "BV1"}, {"bvid": "BV2"}],
                         steps=[dict(detail="向量检索[1][2]", bvid="BV2", start_sec=50)])
    judge = Mock(side_effect=lambda claim, evidence: POINT in str(evidence))
    assert evaluate(report, pack, judge).passed
    report.steps[0]["start_sec"] = 40
    assert not evaluate(report, pack, judge).passed
    report.steps[0]["start_sec"] = 41
    assert not evaluate(report, pack).passed


def test_compression_without_planner_or_model_response(monkeypatch):
    monkeypatch.setenv("EBS_COMPRESS_EVIDENCE", "true")
    cfg = Config.from_env()
    call = Mock(return_value="{}")
    report = synthesize("检索", summaries(), cfg, llm_call=call)
    assert report.sources[0]["url"].endswith("/BV1")
    assert [t["start_sec"] for t in report.per_video[0]["timestamps"]] == [0, 50, 60]
    assert "shared" in call.call_args.args[1]


def test_compare_replays_or_uses_bounded_provider(monkeypatch):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    chat = Mock(side_effect=[json.dumps(data["plan"])] + [json.dumps(data["synthesis"])] * 2)
    monkeypatch.setattr(llm, "chat", chat)
    cfg = Config(llm_api_key="test")
    offline = compare(data, cfg, plan=True)
    chat.assert_not_called()
    assert offline["compressed"]["passed"] and offline["baseline"]["passed"]
    assert offline["compressed"]["estimated_input_tokens"] < offline["baseline"]["estimated_input_tokens"]
    assert compare(data, cfg, live=True, plan=True) == offline
    assert llm._RERANK_NUDGE in chat.call_args_list[0].args[0]
    assert [c.kwargs["max_tokens"] for c in chat.call_args_list] == [1024, 8000, 8000]


def test_compression_can_select_beyond_original_prefix():
    data = {"BV1": {"summary": {"chapters": [
        {"title": "无关介绍", "start": i} for i in range(12)
    ] + [{"title": "参数设置", "start": 12, "bullets": ["其他"] * 4 + ["批次大小"]}]}}}
    call = Mock(return_value='{"overview":"批次大小[1]"}')
    synthesize("批次大小", data, Config(compress_evidence=True), llm_call=call)
    assert "批次大小" in next(line for line in call.call_args.args[1].splitlines()
                            if line.startswith('{"topic"')).split('"chapters"')[1]


def test_shared_only_points_still_render_in_fallback():
    data = {bv: {"summary": {"key_points": [POINT]}} for bv in ("BV1", "BV2")}
    for call in (Mock(return_value="{}"), Mock(side_effect=OSError("offline"))):
        report = synthesize("检索", data, Config(compress_evidence=True), llm_call=call)
        assert call.call_args.args[1].count(POINT) == 1
        assert [v["highlights"] for v in report.per_video] == [[POINT], [POINT]]


def test_chapter_limit_applies_even_to_external_question_lists():
    full = build_evidence("检索", summaries())
    for count, expected in [(0, 3), (1, 3), (4, 4), (5, 5), (9, 5)]:
        pack = compress_evidence(full, [f"问题{i}" for i in range(count)])
        assert all(len(video["chapters"]) == expected for video in pack["videos"])
