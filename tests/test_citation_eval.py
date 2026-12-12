import json
from unittest.mock import Mock

import pytest

from ebsearch.citation_eval import evaluate, main
from ebsearch.models import TopicReport

PACK = {"videos": [
    {"bvid": "BV1", "n": 1, "chapters": [
        {"start_sec": 3, "end_sec": 12, "title": "检索"},
        {"start_sec": 15, "title": "生成"},
        {"start_sec": 20, "title": "评估"},
    ]},
    {"bvid": "BV2", "n": 2, "chapters": [{"start_sec": 3, "title": "切分"}]},
]}


def report(**kw):
    return TopicReport("RAG", sources=[{"bvid": "BV1"}, {"bvid": "BV2"}], **kw)


def test_recall_and_precision_have_different_denominators():
    m = evaluate(report(overview="先检索[1][99]。分数为 1.5。可能有用。能用吗？再生成[0]。"), PACK)
    assert (m.claims, m.citations) == (3, 3)
    assert m.citation_precision == m.citation_recall == 1 / 3
    assert (m.unsupported_claims, m.uncited_strong_claims) == (2, 1)
    assert not m.passed


def test_wrong_source_order_and_step_cross_reference():
    r = report(overview="hello[1]。")
    r.sources.reverse()
    assert evaluate(r, PACK).invalid_citations == 1
    r = report(steps=[dict(detail="检索[1]", bvid="BV2", start_sec=3)])
    assert evaluate(r, PACK).invalid_citations == 1


@pytest.mark.parametrize("sec", [-1, 0, 2, 12, 14, 21, None, 3.5, "3", True])
def test_bad_timestamp_rejected(sec):
    r = report(overview="检索[1]", per_video=[dict(bvid="BV1", timestamps=[dict(start_sec=sec)])])
    m = evaluate(r, PACK)
    assert not m.passed and m.invalid_citations == 1


def test_judge_receives_only_the_cited_chapter():
    judge = Mock(side_effect=lambda claim, evidence: claim.startswith(evidence["chapters"][0]["title"]))
    r = report(steps=[dict(detail="检索[1]。", bvid="BV1", start_sec=11),
                      dict(detail="生成[1]。", bvid="BV1", start_sec=19),
                      dict(detail="切分[1]。", bvid="BV1", start_sec=20)])
    assert evaluate(r, PACK).passed
    m = evaluate(r, PACK, judge)
    assert m.unsupported_claims == 1 and not m.passed
    assert all(len(c.args[1]["chapters"]) == 1 for c in judge.call_args_list)


def test_optional_gate_fails_closed(tmp_path):
    path = tmp_path / "record.json"
    skeleton = report(per_video=[dict(bvid="BV1", highlights=["检索"])])
    for r in (TopicReport("empty"), skeleton, report(overview="错引[3]。"), report(overview="无来源。")):
        path.write_text(json.dumps({"report": r.to_dict(), "evidence": PACK}))
        assert main([str(path)]) == 0
        assert main([str(path), "--gate"]) == 1


@pytest.mark.parametrize("count", [1, 3])
def test_source_count_must_match_even_for_uncited_videos(count):
    r = report(overview="检索[1]。")
    r.sources = [{"bvid": f"BV{i + 1}"} for i in range(count)]
    m = evaluate(r, PACK)
    assert not m.passed and "source count does not match evidence" in m.issues


def test_null_verdict_lists_do_not_hide_other_claims():
    r = report(verdicts=[dict(bvid="BV1", rating="推荐", pros=None, cons=None)])
    assert evaluate(r, PACK).passed
    r.verdicts[0]["pros"] = ["功能丰富[3]。"]
    assert evaluate(r, PACK).invalid_citations == 1
