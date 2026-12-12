"""End-to-end orchestrator: topic -> report.

    search (multi-plan, WBI)  ->  rank/select (heuristic [+ optional rerank])
      ->  fan-out summarize (reuse AIVideoSummary backend)
      ->  synthesize (deepseek-v4-pro)  ->  render Markdown

Each stage is cost-gated: the duration filter + selection cap how many videos get
summarized; exactly one strong-LLM call does the synthesis.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from threading import Event
from typing import Any, Dict, List, Optional

from . import llm
from .classify.query import classify_query
from .config import Config
from .models import ScoredHit, TopicReport, VideoHit, VideoSummary
from .rank.select import select
from .render.markdown import render_markdown
from .search.client import BilibiliSearchClient
from .search.query import plan_questions
from .summarize.fanout import summarize_selected
from .synthesize.report import cancelled_report, synthesize


@dataclass
class ResearchResult:
    topic: str
    report: TopicReport
    markdown: str
    n_candidates: int = 0
    n_selected: int = 0
    n_summarized: int = 0
    stages: Dict[str, Any] = field(default_factory=dict)


def research(topic: str, cfg: Optional[Config] = None, *, logger=None,
             cancel_event: Optional[Event] = None) -> ResearchResult:
    """Stop starting paid work on cancellation, retaining completed evidence."""
    cancel_event = cancel_event or Event()
    cfg = cfg or Config.from_env()
    log = logger or (lambda *a, **k: None)

    # 1) search (optional LLM query expansion)
    client = None
    hits: List[VideoHit] = []
    perspectives = {}
    planning = {"calls": 0, "model": cfg.rerank_model}
    if cfg.query_plan and cfg.llm_api_key and not cancel_event.is_set():
        def complete(system, user):
            if cancel_event.is_set():
                return ""
            planning["calls"] = 1
            return llm.planning_chat(cfg, system, user, planning)

        perspectives = plan_questions(topic, complete)
        log("plan: %d questions" % len(perspectives))
    if not cancel_event.is_set():
        expand = (llm.expand_caller(cfg, cancel_event=cancel_event)
                  if cfg.query_expand and not cfg.query_plan else None)
        client = BilibiliSearchClient(cfg, cancel_event=cancel_event)
        if perspectives:
            hits = client.search_topic(topic, perspectives=perspectives)
        else:
            hits = client.search_topic(topic, llm_complete=expand)
    log("search: %d candidates" % len(hits))

    # 2) rank + select (heuristic always; optional cheap rerank)
    selected: List[ScoredHit] = []
    if hits and not cancel_event.is_set():
        rerank = llm.rerank_caller(cfg, cancel_event=cancel_event) if cfg.allow_llm_rerank else None
        selected = select(hits, cfg, topic, use_llm=cfg.allow_llm_rerank, llm_call=rerank,
                          coverage=client.coverage if perspectives else None)
    log("select: %d chosen" % len(selected))

    # 3) fan-out summarize (reuse backend)
    summaries: List[VideoSummary] = []
    if selected and not cancel_event.is_set():
        summaries = summarize_selected(
            selected, cfg, client=client, logger=logger, cancel_event=cancel_event,
        )
    ok = [s for s in summaries if s.ok]
    log("summarize: %d/%d ok" % (len(ok), len(summaries)))

    # 4) classify the topic to pick an adaptive report shape (cheap/offline-safe),
    #    then synthesize (one strong-model call) + render in that shape.
    report_type = "general"
    if not cancel_event.is_set():
        classifier = llm.expand_caller(cfg, cancel_event=cancel_event) if ok else None
        report_type = classify_query(topic, llm_call=classifier)
        log("classify: report_type=%s" % report_type)
    evidence = [s.to_dict() for s in ok]
    if cfg.evidence_cards:
        mids = {s.hit.bvid: s.hit.mid for s in selected}
        for row in evidence:
            row["mid"] = mids.get(row["bvid"])
    if cancel_event.is_set():
        report = cancelled_report(topic, evidence, report_type)
    else:
        report = synthesize(
            topic, evidence, cfg, report_type=report_type,
            questions=list(perspectives.values()),
            llm_call=llm.synth_caller(cfg, cancel_event=cancel_event),
        )
    if cfg.prefer_recent:
        reasons = {s.hit.bvid: s.reasons["selection_reason"] for s in selected}
        for source in report.sources:
            if source["bvid"] in reasons:
                source["selection_reason"] = reasons[source["bvid"]]
    if cfg.query_plan:
        report.cost["planning"] = planning
    reused = [s for s in ok if s.from_cache]
    report.cost["summaries_reused"] = len(reused)
    # A partial sum would misstate savings for mixed or unpriced results.
    if reused and all(s.saved_cny is not None for s in reused):
        report.cost["saved_cny"] = round(sum(s.saved_cny for s in reused), 6)
    md = render_markdown(report)

    return ResearchResult(
        topic=topic, report=report, markdown=md,
        n_candidates=len(hits), n_selected=len(selected), n_summarized=len(ok),
        stages={
            **({"questions": list(perspectives.values())} if cfg.query_plan else {}),
            "cancelled": report.cost.get("cancelled", False),
            "selected": [{"bvid": s.hit.bvid, "title": s.hit.title,
                          "score": s.score,
                          **({"selection_reason": s.reasons["selection_reason"]}
                             if cfg.prefer_recent else {})} for s in selected],
            "failed": [{"bvid": s.bvid, "error": s.error}
                       for s in summaries if not s.ok],
        },
    )
