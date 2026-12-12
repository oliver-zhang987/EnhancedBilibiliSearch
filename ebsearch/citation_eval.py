"""Offline, sentence-level citation checks for TopicReport and its evidence pack."""
from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .config import Config
from .models import TopicReport
from .synthesize.cards import ROLES, index_fragments, resolve_cards
from .synthesize.report import build_evidence, synthesize

# A judge sees only the cited video's evidence (only the chapter for timed claims).
Judge = Callable[[str, dict], bool]
_MARK = re.compile(r"\[(\d+)\]")
_BREAK = re.compile(r"(?<=[。！？!?；;\n])|(?<=\.)\s+")
_HEDGE = re.compile(r"可能|或许|尚不清楚|有待|值得探讨|[?？]$")


@dataclass
class Metrics:
    claims: int = 0
    citations: int = 0
    unsupported_claims: int = 0
    uncited_strong_claims: int = 0
    invalid_citations: int = 0
    issues: list[str] = field(default_factory=list)

    @property
    def citation_recall(self):
        return (self.claims - self.unsupported_claims) / self.claims if self.claims else 0.0

    @property
    def citation_precision(self):
        return (self.citations - self.invalid_citations) / self.citations if self.citations else 0.0

    @property
    def passed(self):
        return bool(self.claims and self.citations and not self.issues)

    def to_dict(self):
        return dict(asdict(self), citation_recall=self.citation_recall,
                    citation_precision=self.citation_precision, passed=self.passed)


def _chapter(video, sec):
    if type(sec) is not int or sec < 0:
        return None
    chapters = sorted(video["chapters"], key=lambda c: c["start_sec"])
    for i, chapter in enumerate(chapters):
        start = chapter["start_sec"]
        end = chapter.get("end_sec")
        if end is None:
            # Never interpolate across omitted chapters or extrapolate past the last.
            end = (chapters[i + 1]["start_sec"]
                   if i + 1 < len(chapters) and not video.get("sparse") else start + 1)
        if start <= sec < end:
            return chapter
    return None


def evaluate(report: TopicReport, pack: dict, judge: Optional[Judge] = None) -> Metrics:
    """Count each [n] and deep link once. Recall requires at least one support
    per claim, precision requires each citation to stand on its own.
    """
    m = Metrics()
    if report.cost.get("error") or report.cost.get("cancelled"):
        m.issues.append("incomplete synthesis")
    videos = {v["n"]: v for v in pack["videos"]}
    if judge and pack.get("shared"):
        # Expand only the fact's own sources, never another video's text.
        from copy import deepcopy
        videos = deepcopy(videos)
        for fact in pack["shared"]:
            for ref in fact["sources"]:
                video = videos[ref[0]]
                if len(ref) == 1:
                    video.setdefault("key_points", []).append(fact["text"])
                else:
                    ch = _chapter(video, ref[1])
                    if ch:
                        ch.setdefault("points", []).append(fact["text"])
    if len(report.sources) != len(pack["videos"]):
        m.issues.append("source count does not match evidence")
    sources = {}
    for n, source in enumerate(report.sources, 1):
        video = videos.get(n)
        bv = source.get("bvid")
        if not bv or not video or bv != video["bvid"]:
            m.issues.append(f"sources[{n}] does not match evidence")
        else:
            sources[bv] = video

    judgments = {}

    def check(label, claim, evidence):
        m.citations += 1
        valid = bool(evidence)
        if valid and judge and claim:
            key = (claim, evidence["n"], evidence.get("at_sec"))
            if key not in judgments:
                judgments[key] = judge(claim, evidence)
            valid = judgments[key]
        if not valid:
            m.invalid_citations += 1
            m.issues.append(f"invalid {label}: {claim}")
            return False
        return True

    def prose(text, *, strong=True, owner=None, timed=None):
        text = str(text or "")
        refs = _MARK.findall(text)
        chapter = None
        if timed is not None:
            bv, sec = timed.get("bvid"), timed.get("start_sec")
            video = sources.get(bv)
            chapter = _chapter(video, sec) if video else None
            if refs and video and video["n"] not in map(int, refs):
                chapter = None
            if chapter:
                chapter = {"bvid": bv, "n": video["n"], "at_sec": sec, "chapters": [chapter]}
            check(f"{bv}@{sec}", _MARK.sub("", text), chapter)
        for part in _BREAK.split(text):
            claim = _MARK.sub("", part).strip()
            nums = [int(n) for n in _MARK.findall(part)]
            if not nums and (not strong or _HEDGE.search(claim)):
                continue
            supported = False
            for n in nums:
                video = videos.get(n)
                if video and sources.get(video["bvid"]) is not video:
                    video = None
                if video and timed and video["bvid"] == timed.get("bvid"):
                    video = chapter
                supported |= check(f"[{n}]", claim, video)
            if not re.search(r"\w", claim):
                continue
            m.claims += 1
            if not nums and owner:
                supported = check(owner, claim, sources.get(owner))
            elif not nums:
                m.uncited_strong_claims += 1
            if not supported:
                m.unsupported_claims += 1
                m.issues.append(f"unsupported: {claim}")

    if report.evidence_cards is not None:
        # Card links establish attribution, including dissent and context. They
        # are not additional positive entailment judgments about the claim.
        m.issues.extend(report.evidence_issues)
        m.citations += len(report.evidence_issues)
        m.invalid_citations += len(report.evidence_issues)
        _, fragments = index_fragments(pack)
        rows = []
        for card in report.evidence_cards:
            row = dict(section=card.get("section"), index=card.get("index"))
            for item in card.get("items", []):
                fid, role = item.get("id"), item.get("role")
                expected = fragments.get(fid) if isinstance(fid, str) else None
                valid = (expected and role in ROLES and item == dict(expected, role=role)
                         and sources.get(expected["bvid"]))
                if check(f"fragment {fid}", "", valid):
                    row.setdefault(role, []).append(fid)
            rows.append(row)
        canonical, issues = resolve_cards(report, rows, fragments)
        if issues or canonical != report.evidence_cards:
            m.issues.append("invalid evidence card attribution or counts")

    prose(report.overview)
    for row in report.themes:
        prose(row.get("summary"))
    for item in report.consensus + report.disagreements:
        prose(item)
    for row in report.steps:
        timed = row if row.get("bvid") or "start_sec" in row else None
        prose(row.get("detail"), timed=timed)
    for row in report.timeline:
        prose(row.get("event"))
    for row in report.glossary:
        prose(row.get("definition"))
    for row in report.verdicts:
        for item in [row.get("rating"), *(row.get("pros") or []), *(row.get("cons") or [])]:
            prose(item, owner=row.get("bvid"))
    for row in report.comparison.get("options", []):
        for cell in row.get("cells", {}).values():
            prose(cell, owner=row.get("bvid"))
    if not m.claims:
        m.issues.append("no substantive synthesis claims")
    for row in report.per_video:
        for item in row.get("highlights", []):
            prose(item, owner=row.get("bvid"))
        for ts in row.get("timestamps", []):
            prose(ts.get("label"), strong=False, timed=dict(ts, bvid=row.get("bvid")))
    for item in report.gaps + [row.get("reason") for row in report.watch_list]:
        prose(item, strong=False)
    return m


def fixture_summaries(data):
    titles, mids = {}, {}
    for row in data["search"]["data"]["result"]:
        mids.setdefault(row["bvid"], row.get("mid"))
        titles.setdefault(row["bvid"], re.sub(r"</?em>", "", row["title"]))
    return {bv: dict(job["result"], title=titles.get(bv, ""), mid=mids.get(bv))
            for bv, job in data["jobs"].items() if job["status"] == "done"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="recorded golden fixture or {report, evidence} JSON")
    parser.add_argument("--gate", action="store_true", help="fail on empty output or any issue")
    args = parser.parse_args(argv)
    data = json.loads(args.input.read_text(encoding="utf-8"))
    if "report" in data:
        report, pack = TopicReport.from_dict(data["report"]), data["evidence"]
    else:
        summaries = fixture_summaries(data)
        cfg = Config(evidence_cards=data.get("evidence_cards") is True,
                     vs_evidence=data.get("vs_evidence") is True)
        pack = build_evidence(data["topic"], summaries, evidence_cards=cfg.evidence_cards,
                              vs_evidence=cfg.vs_evidence)
        report = synthesize(data["topic"], summaries, cfg, report_type=data["classification"],
                            llm_call=lambda *_: json.dumps(data["synthesis"]))
    result = evaluate(report, pack)
    if data.get("evidence_cards") is True and not report.evidence_cards:
        result.issues.append("missing expected evidence cards")
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    return int(args.gate and not result.passed)


if __name__ == "__main__":
    raise SystemExit(main())
