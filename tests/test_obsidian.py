"""Offline note export. Only tests use a YAML parser."""
from unittest.mock import Mock

import pytest
import yaml

from ebsearch import cli
from ebsearch.models import TopicReport
from ebsearch.pipeline import ResearchResult
from ebsearch.render import render_markdown, render_obsidian
from tests.test_render import BV, _report


def _split_note(note):
    assert note.startswith("---\n")
    header, body = note[4:].split("\n---\n\n", 1)
    return yaml.safe_load(header), body


def test_note_preserves_citations_and_source_order():
    report = _report()
    report.report_type = "how_to"
    report.steps = [{"title": "准备", "bvid": BV, "start_sec": 12}]
    report.sources.extend([{"bvid": "BV1aaaaaaaaa"}, {}, {"bvid": BV}])
    header, body = _split_note(render_obsidian(report))
    assert header == {
        "title": report.topic,
        "generated_at": report.generated_at,
        "report_type": "how_to",
        "tags": ["ebsearch", "bilibili"],
        "source_bvids": [BV, "BV1aaaaaaaaa"],
    }
    assert body == render_markdown(report)
    assert f"〔{BV}〕" in body
    assert f"[`05:00 检索阶段`](https://www.bilibili.com/video/{BV}?t=300)" in body
    assert f"[`00:12`](https://www.bilibili.com/video/{BV}?t=12)" in body


@pytest.mark.parametrize("title", ['专题: "RAG" # 标签\n---\ntags: [other]', "yes", "🐈\u0085a\u2028b\u2029c"])
def test_title_is_one_yaml_string_and_empty_sources_are_a_list(title):
    header, body = _split_note(render_obsidian(TopicReport(topic=title)))
    assert header["title"] == title
    assert header["tags"] == ["ebsearch", "bilibili"]
    assert header["source_bvids"] == []
    assert "?t=" not in body


@pytest.mark.parametrize("mode", ["file", "stdout", "plain"])
def test_cli_uses_the_completed_run_once(tmp_path, monkeypatch, capsys, mode):
    monkeypatch.chdir(tmp_path)
    report = _report()
    result = ResearchResult(report.topic, report, "# Already rendered\n")
    run = Mock(return_value=result)
    monkeypatch.setattr(cli, "research", run)
    args = [report.topic]
    if mode != "plain":
        args.append("--obsidian")
    if mode == "file":
        args.extend(["--out", "笔记.md"])

    assert cli.main(args) == 0
    run.assert_called_once()
    text = capsys.readouterr().out
    if mode == "file":
        assert not text
        text = (tmp_path / "笔记.md").read_text(encoding="utf-8")
    if mode != "plain":
        header, text = _split_note(text)
        assert header["source_bvids"] == [BV]
    assert text == result.markdown


def test_note_escapes_noncharacters_and_lone_surrogates(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    title = "🐈\ufffe\uffff\ud800x\udfff"
    report = TopicReport(topic=title)
    result = ResearchResult(title, report, render_markdown(report))
    monkeypatch.setattr(cli, "research", Mock(return_value=result))
    assert cli.main([title, "--obsidian", "--out", "note.md"]) == 0
    header, body = _split_note((tmp_path / "note.md").read_text(encoding="utf-8"))
    assert header["title"] == title
    assert r"\ud800x\udfff" in body
