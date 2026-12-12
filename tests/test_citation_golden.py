"""Offline CLI gates across synthetic research topics."""
import json
import re
from pathlib import Path

import pytest

from ebsearch import citation_eval, compare, llm
from ebsearch.models import TopicReport
from ebsearch.synthesize.compress import compress_evidence
from ebsearch.synthesize.report import build_evidence

FIXTURES = Path(__file__).parent / "fixtures"


def load_case(name):
    data = json.loads((FIXTURES / f"{name}_research.json").read_text(encoding="utf-8"))
    assert data["synthetic"]
    pack = build_evidence(data["topic"], citation_eval.fixture_summaries(data))
    report = TopicReport(topic=data["topic"], report_type=data["classification"],
                         sources=[{"bvid": v["bvid"]} for v in pack["videos"]],
                         **data["synthesis"])
    compact = compress_evidence(pack, [row["question"] for row in data["plan"]])
    return report, pack, compact


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("*_research.json")), ids=lambda path: path.stem)
def test_research_fixture_is_synthetic(path):
    def check_uploader(obj):
        if "uploader" in obj:
            assert obj["uploader"].startswith("示例UP主")
        return obj

    data = json.loads(path.read_text(encoding="utf-8"), object_hook=check_uploader)
    assert data["synthetic"] is True
    # Include rejected candidates, job keys and citations, even if replay skips them.
    assert not re.search(r"BV[a-zA-Z0-9]{10}", json.dumps(data, ensure_ascii=False))


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("*_research.json")), ids=lambda path: path.stem)
def test_all_replays_pass_cli_gates(path, capsys, monkeypatch):
    monkeypatch.setattr(llm, "chat", lambda *a, **kw: pytest.fail("unexpected model call"))
    assert citation_eval.main([str(path), "--gate"]) == 0
    baseline = json.loads(capsys.readouterr().out)
    assert compare.main([str(path), "--plan"]) == 0
    comparison = json.loads(capsys.readouterr().out)
    assert 3 <= len(comparison["planning"]["questions"]) <= 5
    for result in (baseline, comparison["baseline"], comparison["compressed"]):
        assert result["passed"] and not result["issues"]
        assert result["citation_recall"] == result["citation_precision"] == 1
        assert result["unsupported_claims"] == result["uncited_strong_claims"] == 0


def test_debate_keeps_negation_and_attributes_each_position():
    report, full, compact = load_case("debate")
    assert compact["shared"] == [{"text": "按住切换键可临时改变对齐方式",
                                  "sources": [[1], [2], [3]]}]
    assert [v["key_points"] for v in compact["videos"]] == [
        ["应默认开启自动对齐"], ["不应默认开启自动对齐"], []]

    def judge(claim, evidence):
        # Exact equality avoids matching the positive claim inside its negation.
        return claim.rstrip("。") in evidence["key_points"]

    for pack in (full, compact):
        assert citation_eval.evaluate(report, pack, judge).passed
    report.disagreements = ["应默认开启自动对齐[2]。", "不应默认开启自动对齐[1]。"]
    for pack in (full, compact):
        metrics = citation_eval.evaluate(report, pack, judge)
        assert not metrics.passed and metrics.unsupported_claims == 2


def test_long_video_boundaries_and_omitted_chapters():
    report, full, compact = load_case("long")
    assert len(full["videos"][0]["chapters"]) == 12
    assert [ch["start_sec"] for ch in compact["videos"][0]["chapters"]] == [0, 1800, 3510]
    report.steps = [report.steps[1]]
    report.overview = ""

    def judge(claim, evidence):
        return claim.rstrip("。") in evidence["chapters"][0].get("points", [])

    for pack in (full, compact):
        assert citation_eval.evaluate(report, pack, judge).passed
    report.steps[0]["start_sec"] = 2129
    assert citation_eval.evaluate(report, full, judge).passed
    # Sparse packs must not interpolate from 1800 all the way to 3510.
    assert not citation_eval.evaluate(report, compact).passed
    report.steps[0]["start_sec"] = 2130
    assert not citation_eval.evaluate(report, full, judge).passed


@pytest.mark.parametrize("name", ["long", "sparse"])
def test_bad_reports_fail_cli_gate(name, tmp_path, capsys):
    report, pack, _ = load_case(name)
    if name == "long":
        report.steps[-1]["start_sec"] = 3601
        bad_ref = "BV_SYNTH_AUDIO@3601"
    else:
        assert report.sources == [{"bvid": "BV_SYNTH_FOLD"}]
        report.glossary[0]["definition"] = "山谷折形成凹下的折痕[2]。"
        bad_ref = "[2]"
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"report": report.to_dict(), "evidence": pack}), encoding="utf-8")
    assert citation_eval.main([str(path), "--gate"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert any(bad_ref in issue for issue in result["issues"])
    assert not result["passed"] and result["unsupported_claims"] == 1
