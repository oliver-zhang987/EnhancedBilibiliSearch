"""Synthetic, single-call evidence card replays."""
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from ebsearch.citation_eval import evaluate, fixture_summaries
from ebsearch.config import Config
from ebsearch.models import TopicReport
from ebsearch.render import render_markdown, render_obsidian
from ebsearch.synthesize.report import synthesize


@pytest.fixture
def case():
    data = json.loads((Path(__file__).parent / "fixtures/cards_research.json").read_text())
    assert data["synthetic"]
    return fixture_summaries(data), data["synthesis"]


def run(case, compact=False, enabled=True):
    summaries, response = case
    call = Mock(return_value=json.dumps(response))
    report = synthesize("灯箱", summaries, Config(evidence_cards=enabled, compress_evidence=compact),
                        llm_call=call)
    call.assert_called_once()
    prompt = call.call_args.args[1]
    pack = json.loads(next(line for line in prompt.splitlines() if line.startswith('{"topic"')))
    return report, pack


@pytest.mark.parametrize("compact", [False, True])
def test_roles_counts_origin_and_exports(case, compact):
    case[1]["evidence_cards"][0].update(excerpt="伪造", start_sec=888, url="javascript:bad")
    report, pack = run(case, compact)
    assert evaluate(report, pack).passed and "mid" not in str(pack)
    card = report.evidence_cards[0]
    assert (card["up_count"], card["support_count"]) == (1, 2)
    assert [(i["role"], i["start_sec"]) for i in card["items"]] == [
        ("support", 0), ("support", 75), ("oppose", 110), ("background", 43)]
    assert card["items"][2]["excerpt"].startswith("不建议")
    assert TopicReport.from_dict(report.to_dict()) == report
    md = render_markdown(report)
    assert render_obsidian(report).endswith(md)
    assert "本报告中 2 个视频（1 位 UP 主）支持" in md
    assert "**仅背景** [`00:43 视频 4`](https://www.bilibili.com/video/BV_SYNTH_DIAL?t=43)" in md
    assert "伪造" not in md and "javascript:" not in md
    card["items"][0]["start_sec"] = 888
    assert not evaluate(report, pack).passed


def test_shared_and_missing_fragments(case):
    summaries, response = case
    for row in list(summaries.values())[:2]:
        row["summary"]["chapters"][0]["bullets"] = ["暗室建议开启渐暗"]
    response["evidence_cards"][0]["support"] = ["S1R1", "S1R2", "V1C1P1", "V1C99", {}]
    report, pack = run(case, True)
    assert pack["shared"][0]["source_ids"] == ["S1R1", "S1R2"]
    items = report.evidence_cards[0]["items"]
    assert [(i["n"], i["start_sec"], i["excerpt"]) for i in items[:2]] == [
        (1, 0, "暗室建议开启渐暗"), (2, 75, "暗室建议开启渐暗")]
    metrics = evaluate(report, pack)
    assert not metrics.passed and metrics.invalid_citations == len(report.evidence_issues) == 3


def test_no_guessed_time_conflicting_roles_or_unsafe_markdown(case):
    summaries, response = case
    del summaries["BV_SYNTH_NIGHT"]["summary"]["chapters"][0]["start"]
    summaries["BV_SYNTH_DIAL"]["summary"]["chapters"][0]["bullets"] = [
        '<img src=x onerror=alert(1)>\n[x](javascript:alert(1))']
    response["evidence_cards"][0]["oppose"].append("V2C1P1")
    report, _ = run(case, True)
    assert report.evidence_cards[0]["support_count"] == 0
    assert len(report.evidence_issues) == 3
    md = render_markdown(report)
    assert "&lt;img" in md and "<img" not in md and "](javascript:" not in md


def test_disabled_ignores_unsolicited_cards(case):
    report, pack = run(case, enabled=False)
    # Same response length keeps the legacy chars_out accounting identical.
    case[1]["ignored_fields"] = case[1].pop("evidence_cards")
    baseline, plain = run(case, enabled=False)
    baseline.generated_at = report.generated_at
    assert pack == plain and "point_ids" not in str(pack)
    assert "evidence_cards" not in report.to_dict() and "evidence_issues" not in report.to_dict()
    assert report.to_dict() == baseline.to_dict()
    assert render_obsidian(report) == render_obsidian(baseline)


def test_pipeline_matches_mids_by_bv_and_persists_selection_reasons(monkeypatch, case):
    from ebsearch import pipeline
    from ebsearch.models import VideoHit, VideoSummary

    summaries, response = case
    now = 1_800_000_000
    monkeypatch.setattr("ebsearch.rank.select._now", lambda: now)
    hits = [VideoHit(bvid=bv, title="灯箱", duration_sec=600, play=2000, mid=row["mid"])
            for bv, row in summaries.items()]
    hits[0].play, hits[0].pubdate = 15, now
    monkeypatch.setattr(pipeline.BilibiliSearchClient, "search_topic", Mock(return_value=hits))
    monkeypatch.setattr(pipeline, "summarize_selected", Mock(return_value=[
        VideoSummary(bvid=bv, ok=True, summary=row["summary"]) for bv, row in summaries.items()]))
    monkeypatch.setattr(pipeline, "classify_query", Mock(return_value="general"))
    monkeypatch.setattr(pipeline.llm, "synth_caller", lambda *a, **kw: lambda *_: json.dumps(response))
    result = pipeline.research("灯箱", Config(prefer_recent=True, evidence_cards=True))
    assert result.report.evidence_cards[0]["up_count"] == 1
    selected = result.stages["selected"]
    assert all(s["selection_reason"] for s in selected)
    assert selected[-1]["bvid"] == hits[0].bvid
    assert "放宽播放门槛" in result.report.sources[0]["selection_reason"]
    assert result.markdown.count("入选原因") == 4
