"""Obsidian notes with YAML properties and the report's original timestamp links."""
from __future__ import annotations

import json
import re
from typing import Optional

from ..models import TopicReport
from .markdown import render_markdown


def obsidian_frontmatter(report: TopicReport) -> str:
    """Emit a YAML mapping using JSON-quoted strings and flow-style lists."""
    bvids = dict.fromkeys(
        s["bvid"] for s in report.sources or [] if s.get("bvid")
    )
    properties = {
        "title": report.topic,
        "generated_at": report.generated_at,
        "report_type": report.report_type,
        "tags": ["ebsearch", "bilibili"],
        "source_bvids": list(bvids),
    }
    lines = ["---"]
    for key, value in properties.items():
        encoded = json.dumps(value, ensure_ascii=False)
        # Escape YAML line breaks and forbidden code points. Keep real emoji
        # intact: YAML readers need not combine JSON's escaped surrogate pairs.
        encoded = re.sub(r"[\x7f-\x9f\u2028\u2029\ud800-\udfff\ufffe\uffff]",
                         lambda m: f"\\u{ord(m[0]):04x}", encoded)
        lines.append(f"{key}: {encoded}")
    return "\n".join(lines) + "\n---\n\n"


def render_obsidian(report: TopicReport, *, markdown: Optional[str] = None) -> str:
    """Reuse an already rendered report when exporting a completed run."""
    body = render_markdown(report) if markdown is None else markdown
    return obsidian_frontmatter(report) + body.encode("utf-8", "backslashreplace").decode("utf-8")
