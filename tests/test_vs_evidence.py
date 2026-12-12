"""Synthetic videoSummary contract, billing-safe retries and attribution."""
import json
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from threading import Event
from unittest.mock import Mock
from urllib.error import HTTPError, URLError

import pytest

from ebsearch.citation_eval import evaluate, fixture_summaries
from ebsearch.config import Config
from ebsearch.models import ScoredHit, VideoHit
from ebsearch.render import render_markdown, render_obsidian
from ebsearch.summarize import fanout
from ebsearch.synthesize.report import build_evidence, synthesize


@pytest.fixture
def case():
    return json.loads((Path(__file__).parent / "fixtures/excerpts_research.json").read_text())


@pytest.fixture
def backend(monkeypatch, case):
    post = Mock(return_value={"job_id": "j"})
    get = Mock(return_value=case["jobs"]["BV_SYNTH_BRIDGE"])
    monkeypatch.setattr(fanout, "_post", post)
    monkeypatch.setattr(fanout, "_get", get)
    monkeypatch.setattr(fanout, "time", Mock(time=Mock(side_effect=range(50))))
    return post, get


def submit(kind="human", asr=False, enabled=True, cancel=None):
    client = Mock()
    hit = VideoHit("BV_SYNTH_BRIDGE", url="https://video.invalid/bridge")
    client.fetch_subtitle.return_value = ([{"text": "纸桥"}] if kind != "none" else [],
                                         {"id": hit.bvid}, kind)
    cfg = Config(backend_url="https://jobs.invalid", allow_asr=asr, vs_evidence=enabled)
    result, = fanout.summarize_selected([ScoredHit(hit)], cfg, client=client, cancel_event=cancel,
                                        per_video_timeout=10)
    return result


def http(code):
    # Python 3.9 needs a file when pytest probes the exception for a parameter ID.
    return HTTPError("https://jobs.invalid", code, "test", {}, BytesIO())


@pytest.mark.parametrize("kind,asr,job", [
    ("human", True, "transcript"), ("ai", False, "transcript"),
    ("ai", True, "url"), ("none", True, "url"),
])
def test_submission_and_old_backend(backend, kind, asr, job):
    post, get = backend
    del get.return_value["result"]["summary"]["evidence"]
    result = submit(kind, asr)
    assert result.ok and "evidence" not in result.summary
    body = post.call_args.args[1]
    assert post.call_count == 1 and body["type"] == job and body["include_evidence"] is True
    get.assert_called_once_with("https://jobs.invalid/api/jobs/j", None)


@pytest.mark.parametrize("error", [http(422), http(400), URLError(ConnectionRefusedError())])
def test_rejection_retries_only_once_with_original_payload(backend, error):
    post, get = backend
    post.side_effect = [error, {"job_id": "j"}]
    assert submit().ok
    first, second = post.call_args_list
    assert first.args[1] == {**second.args[1], "include_evidence": True}
    assert "include_evidence" not in second.args[1] and get.call_count == 1
    post.reset_mock()
    post.side_effect = [http(422), http(422)]
    assert not submit().ok and post.call_count == 2
    post.reset_mock()
    post.side_effect = http(422)
    assert not submit(enabled=False).ok and post.call_count == 1


@pytest.mark.parametrize("error", [
    TimeoutError(), URLError(ConnectionResetError()), ValueError("bad response"),
    http(401), http(402), http(429), http(451), http(500), http(502),
])
def test_no_duplicate_job_on_ambiguous_or_policy_error(backend, error):
    post, get = backend
    post.side_effect = error
    result = submit()
    assert not result.ok and post.call_count == 1 and not get.called
    if getattr(error, "code", None) == 451:
        assert "创作者" in result.error


def test_no_fallback_after_cancellation(backend):
    cancel = Event()

    def reject(*args):
        cancel.set()
        raise http(422)

    post, get = backend
    post.side_effect = reject
    assert submit(cancel=cancel).error == "cancelled"
    assert post.call_count == 1 and not get.called


def test_transient_poll_failure_preserves_evidence(backend):
    post, get = backend
    get.side_effect = [TimeoutError(), {"status": "running"}, get.return_value]
    result = submit()
    assert result.ok and result.summary["evidence"]["passages"]
    assert post.call_count == 1
    assert [c.args[0] for c in get.call_args_list] == ["https://jobs.invalid/api/jobs/j"] * 3


def test_retry_failed_view_by_id_only(backend):
    post, get = backend
    get.side_effect = [http(500), {"status": "running"}, {}, TimeoutError(), {"status": "done",
                       "from_cache": True, "result": {"summary": {"tldr": "纸桥"}}}]
    result = submit()
    assert result.ok and result.from_cache and post.call_count == 1
    assert [c.args[0].split("/")[-1] for c in get.call_args_list] == [
        "j", "j", "j", "j?include_evidence=false", "j?include_evidence=false"]


def replay(rows, response, **options):
    call = Mock(return_value=json.dumps(response))
    report = synthesize("桥面", rows, Config(**options), llm_call=call)
    call.assert_called_once()
    prompt = call.call_args.args[1]
    pack = json.loads(next(line for line in prompt.splitlines() if line.startswith('{"topic"')))
    return report, pack, prompt


@pytest.mark.parametrize("compact", [False, True])
def test_position_source_timing_and_verifier(case, backend, compact):
    response = case["synthesis"]
    response["evidence_cards"][0].update(start=999, excerpt="伪造", hits=[{}])
    rows = [submit().to_dict()]
    report, pack, prompt = replay(rows, response, evidence_cards=True, vs_evidence=True,
                                  compress_evidence=compact)
    video, = pack["videos"]
    assert video["key_point_ids"] == ["V1K1", None] and "未找到原文支撑" in prompt
    assert video["key_evidence"][1] == {"status": "not_found"}
    assert evaluate(report, pack).passed
    key, visual = report.evidence_cards
    assert key["support_count"] == 1
    item, = key["items"]
    assert (item["start_sec"], item["excerpt"]) == (9, "把桥面折成波纹。")
    assert item["hits"] == [
        dict(start=9.75, end=12.25, source="subtitle", text="把桥面折成波纹。", score=0.92),
        dict(start=31, end=35, source="asr", text="再沿着波纹折一次。", score=0.55)]
    assert visual["items"][0]["start_sec"] == 23
    md = render_markdown(report)
    assert all(word in md for word in ("?t=9)", "?t=31)", "?t=23)", "画面记录", "语音转写", "角色由模型判断"))
    assert "伪造" not in md and render_obsidian(report).endswith(md)
    item["hits"][1]["source"] = "vision"
    assert not evaluate(report, pack).passed


def test_no_cards_and_no_view_are_independent(case, monkeypatch):
    monkeypatch.delenv("EBS_VS_EVIDENCE", raising=False)
    assert not Config.from_env().vs_evidence
    monkeypatch.setenv("EBS_VS_EVIDENCE", "on")
    assert Config.from_env().vs_evidence
    rows = fixture_summaries(case)
    response = case["synthesis"]
    report, pack, prompt = replay(rows, response, vs_evidence=True)
    assert report.evidence_cards is None and "把桥面折成波纹。" in prompt
    assert "key_point_ids" not in pack["videos"][0]
    legacy = replay(rows, response, evidence_cards=True)
    del rows["BV_SYNTH_BRIDGE"]["summary"]["evidence"]
    fallback = replay(rows, response, evidence_cards=True, vs_evidence=True)
    assert legacy[1:] == fallback[1:]
    assert legacy[0].evidence_cards == fallback[0].evidence_cards


def test_invalid_hits_do_not_shift_or_poison_siblings(case):
    rows = fixture_summaries(case)
    view = rows["BV_SYNTH_BRIDGE"]["summary"]["evidence"]
    view["key_points"][0]["hits"] = [{"passage": True, "score": 1}, {"passage": -1, "score": 1}]
    view["key_points"][1] = {"status": "matched", "hits": [
        {"passage": 1, "score": float("nan")}, {"passage": 0, "score": .4},
        {"passage": 1, "score": 1}]}
    for bad in ({"start": True}, {"end": 1}, {"source": []}, {"text": "字" * 121},
                {"start": -1}, {"end": float("inf")}, {"text": "\ud800"}):
        view["passages"][2] = dict(start=23, end=23, source="vision", text="字") | bad
        video, = build_evidence("纸桥", rows, vs_evidence=True)["videos"]
        assert "point_evidence" not in video["chapters"][0]
        first, second = video["key_evidence"]
        assert first is None and [h["start"] for h in second["hits"]] == [31]
    for bad in ([], "oops", {"passages": None}, {"passages": [], "chapters": [None]}):
        rows["BV_SYNTH_BRIDGE"]["summary"]["evidence"] = bad
        assert build_evidence("纸桥", rows, vs_evidence=True) == build_evidence("纸桥", rows)


def test_compression_moves_only_selected_excerpts_and_escapes_text(case):
    rows = fixture_summaries(case)
    summary = rows["BV_SYNTH_BRIDGE"]["summary"]
    summary["key_points"] = ["无关"] * 5 + summary["key_points"]
    summary["evidence"]["key_points"][:0] = [None] * 5
    summary["evidence"]["passages"][1]["text"] = "<img>\n[x](javascript:bad)"
    rows["BV_SYNTH_OTHER"] = deepcopy(rows["BV_SYNTH_BRIDGE"])
    other = rows["BV_SYNTH_OTHER"]["summary"]
    other["evidence"]["passages"][1].update(start=81, end=84, text="另一座桥。")
    response = {"consensus": ["桥面折成波纹[1][2]"], "evidence_cards": [
        {"section": "consensus", "index": 1, "support": ["S2R1", "S2R2"]}]}
    report, pack, _ = replay(rows, response, evidence_cards=True, vs_evidence=True,
                             compress_evidence=True)
    assert pack["shared"][1]["text"] == "桥面折成波纹"
    assert [i["start_sec"] for i in report.evidence_cards[0]["items"]] == [9, 81]
    md = render_markdown(report)
    assert "&lt;img&gt;" in md and "另一座桥" in md and "](javascript:" not in md
    assert evaluate(report, pack).passed


def test_excerpt_controls_are_inert_in_both_exports(case):
    report, _, _ = replay(fixture_summaries(case), case["synthesis"],
                          evidence_cards=True, vs_evidence=True)
    first, second = report.evidence_cards
    controls = "".join(map(chr, [*range(32), *range(127, 160),
                                 0x061C, 0x200E, 0x200F,
                                 *range(0x202A, 0x202F), *range(0x2066, 0x206A)]))
    first["items"][0]["hits"][0]["text"] = "字幕甲" + controls + "<乙>"
    legacy = second["items"][0]
    del legacy["hits"]
    legacy["excerpt"] = "摘要甲" + controls + "<乙>"
    for rendered in (render_markdown(report), render_obsidian(report)):
        for label in ("字幕甲", "摘要甲"):
            assert label + " " * len(controls) + "&lt;乙&gt;" in rendered
