"""Read-only comparison of two stored reports. No pipeline or provider imports."""
from __future__ import annotations

import re
from collections import defaultdict
from difflib import SequenceMatcher

_MARK = re.compile(r"\[([0-9]+)\]")


def _sources(record):
    report = record.get("report") or {}
    cost = report.get("cost") or {}
    if record.get("status") == "cancelled" or cost.get("cancelled"):
        raise ValueError("已取消的报告无法对比，请选择已完成的报告。")
    if record.get("status", "done") != "done" or cost.get("error"):
        raise ValueError("报告未成功完成，无法对比。")
    sources = report.get("sources") or []
    if record.get("n_summarized") == 0 or not sources:
        raise ValueError("空报告没有可对比的来源，请选择有摘要的报告。")
    if any(not isinstance(s, dict) or not isinstance(s.get("bvid"), str) or not s["bvid"]
           for s in sources):
        raise ValueError("报告来源缺少 BV 号，无法对比。")
    return [dict(n=n, bvid=s["bvid"], title=s.get("title") or s["bvid"])
            for n, s in enumerate(sources, 1)]


def _claims(report, sources):
    """Keep original numbered citations for display, align by unordered BV set."""
    groups = defaultdict(dict)
    for section in ("consensus", "disagreements"):
        for text in report.get(section) or []:
            if not isinstance(text, str):
                continue
            refs = _MARK.findall(text)
            if not refs or any(len(n) > 6 or not 1 <= int(n) <= len(sources) for n in refs):
                continue
            cited = [sources[n - 1] for n in dict.fromkeys(map(int, refs))]
            plain = " ".join(_MARK.sub("", text).split())
            if not plain or len(plain) > 2000:
                continue
            key = (section, frozenset(s["bvid"] for s in cited))
            groups[key][plain] = dict(text=text, references=cited)
    return groups


def compare_reports(before, after):
    """Only pair unambiguous edits after removing unchanged claims."""
    left, right = _sources(before), _sources(after)
    # Match the web selector’s Unicode lowercasing (e.g. ß stays distinct from ss).
    topics = [" ".join((r.get("topic") or "").split()).lower() for r in (before, after)]
    if not topics[0] or topics[0] != topics[1]:
        raise ValueError("请选择同一主题的两份报告。")
    old = {s["bvid"]: s for s in left}
    new = {s["bvid"]: s for s in right}
    changes = []
    previous = _claims(before["report"], left)
    current = _claims(after["report"], right)
    for key, a in previous.items():
        b = current.get(key, {})
        removed, added = a.keys() - b.keys(), b.keys() - a.keys()
        if len(removed) != 1 or len(added) != 1:
            continue
        x, y = removed.pop(), added.pop()
        if SequenceMatcher(None, x, y, autojunk=False).ratio() >= 0.65:
            changes.append(dict(section=key[0], before=a[x], after=b[y]))
    return dict(added=[s for bv, s in new.items() if bv not in old],
                no_longer_cited=[s for bv, s in old.items() if bv not in new],
                changes=changes)
