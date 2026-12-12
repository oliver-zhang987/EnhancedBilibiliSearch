"""Replay a fixed corpus twice. Only --live sends prompts to a model provider."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import llm
from .citation_eval import evaluate, fixture_summaries
from .config import Config
from .search.query import plan_questions
from .synthesize.compress import compress_evidence
from .synthesize.report import build_evidence, synthesize


def estimate_tokens(prompt):
    """Rough mixed-language estimate, independent of provider tokenizers."""
    text = prompt["system"] + prompt["user"]
    return (sum(1 if char.isascii() else 4 for char in text) + 3) // 4


def compare(data, cfg, *, live=False, plan=False):
    topic, kind = data["topic"], data["classification"]
    summaries = fixture_summaries(data)
    questions = []
    results = {}
    if plan:
        usage = {}

        def complete(system, user):
            if not live:
                return json.dumps(data["plan"])
            return llm.planning_chat(cfg, system, user, usage)

        questions = list(plan_questions(topic, complete).values())
        if not questions:
            raise ValueError("planning failed or fewer than three distinct questions")
        results["planning"] = dict(usage, questions=questions)

    for name, compact in (("baseline", False), ("compressed", True)):
        cards = data.get("evidence_cards") is True
        excerpts = data.get("vs_evidence") is True
        pack = build_evidence(topic, summaries, all_fragments=compact, evidence_cards=cards,
                              vs_evidence=excerpts)
        if compact:
            pack = compress_evidence(pack, questions)
        prompt = {}
        usage = {}

        def call(system, user):
            prompt.update(system=system, user=user)
            # One provider for a controlled comparison. No fallback or retries.
            if not live:
                return json.dumps(data["synthesis"])
            return llm.chat(system, user, model=cfg.synth_model, base_url=cfg.llm_base_url,
                            api_key=cfg.llm_api_key, max_tokens=8000, usage=usage)

        call.usage = usage
        replay = Config(synth_model=cfg.synth_model, compress_evidence=compact,
                        evidence_cards=cards, vs_evidence=excerpts)
        report = synthesize(topic, summaries, replay, llm_call=call, report_type=kind,
                            questions=questions)
        if report.cost.get("error"):
            raise RuntimeError(f"{name} synthesis failed")
        results[name] = dict(evaluate(report, pack).to_dict(), usage=usage,
                             estimated_input_tokens=estimate_tokens(prompt))
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--plan", action="store_true", help="guide compression with subquestions")
    parser.add_argument("--live", action="store_true", help="send fixture to EBS_LLM_BASE_URL (billable)")
    args = parser.parse_args(argv)
    cfg = Config.from_env() if args.live else Config()
    if args.live and (not cfg.llm_api_key or cfg.synth_base_url or cfg.synth_proxy or cfg.synth_api_key):
        parser.error("set EBS_LLM_API_KEY and use a single shared provider without synthesis overrides")
    data = json.loads(args.fixture.read_text(encoding="utf-8"))
    result = compare(data, cfg, live=args.live, plan=args.plan)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(not all(result[k]["passed"] for k in ("baseline", "compressed")))


if __name__ == "__main__":
    raise SystemExit(main())
