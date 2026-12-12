"""Bind model-selected roles to timed excerpts from the final synthesis input."""
from __future__ import annotations

import re
from copy import deepcopy

# Existing summary preview budget: 100 code points plus one truncation mark.
SUMMARY_CHARS = 100
ROLES = {"support": "支持", "oppose": "反对", "background": "仅背景"}
SECTIONS = ("consensus", "disagreements")
LIMIT = 2
FIELDS = (
    ',\n  "evidence_cards": [{"section":"consensus","index":1,'
    '"support":["V1C1P1"],"oppose":[],"background":[]}]'
)
INSTRUCTIONS = (
    f" 对 consensus 和 disagreements 各前 {LIMIT} 条，每条写成一个可判断的主张，"
    "并在 evidence_cards 中按 section（数组名）和 index（从 1 起）对应。"
    "只填证据包中的片段 ID：point_ids 与 points、shared 的 source_ids 与 sources 按位置对应，"
    "title_id 对应章节标题。support 直接支持，oppose 明确反对，background 仅背景。"
    "每个视频每条主张最多选一个最贴切的片段，无证据留空数组，禁止编造或返回链接、时间和摘录。"
)


def index_fragments(pack):
    """Annotate a copy, leaving the fallback pack untouched. Never guess a time."""
    sent = deepcopy(pack)
    videos = {v["n"]: v for v in sent["videos"]}
    fragments = {}

    def register(fid, n, sec, text, match=None):
        bv = videos[n]["bvid"]
        if not re.fullmatch(r"BV[A-Za-z0-9_]+", bv):
            return None
        if match:
            if match["status"] == "not_found":
                return None
            # Preserve both intervals. The first hit supplies the legacy link
            # and preview, and both hits together still count as one BV.
            first = match["hits"][0]
            fragments[fid] = dict(id=fid, n=n, bvid=bv, start_sec=int(first["start"]),
                                  excerpt=first["text"], hits=match["hits"])
        else:
            if type(sec) is not int or sec < 0 or not isinstance(text, str) or not text.strip():
                return None
            text = text.strip()
            preview = text[:SUMMARY_CHARS] + ("…" if len(text) > SUMMARY_CHARS else "")
            fragments[fid] = dict(id=fid, n=n, bvid=bv, start_sec=sec, excerpt=preview)
        return fid

    for n, video in videos.items():
        if "key_evidence" in video:
            video["key_point_ids"] = [
                register(f"V{n}K{j}", n, None, point, match)
                for j, (point, match) in enumerate(zip(video["key_points"], video["key_evidence"]), 1)
            ]
        for i, chapter in enumerate(video["chapters"], 1):
            if chapter.get("untimed") and "point_evidence" not in chapter:
                continue
            sec = None if chapter.get("untimed") else chapter["start_sec"]
            prefix = f"V{n}C{i}"
            if chapter.get("points"):
                matches = chapter.get("point_evidence") or [None] * len(chapter["points"])
                chapter["point_ids"] = [
                    register(f"{prefix}P{j}", n, sec, point, match)
                    for j, (point, match) in enumerate(zip(chapter["points"], matches), 1)
                ]
            elif chapter.get("title"):
                chapter["title_id"] = register(prefix, n, sec, chapter["title"])
    for i, fact in enumerate(sent.get("shared", []), 1):
        matches = fact.get("source_evidence") or [None] * len(fact["sources"])
        fact["source_ids"] = [
            register(f"S{i}R{j}", ref[0], ref[1] if len(ref) == 2 else None, fact["text"], match)
            for j, (ref, match) in enumerate(zip(fact["sources"], matches), 1)
        ]
    return sent, fragments


def resolve_cards(report, rows, fragments):
    """Resolve only allowed keys. Conflicting roles cannot count as a vote."""
    cards, issues = [], []
    seen = set()
    if not isinstance(rows, list):
        return [], ["invalid evidence_cards"]
    for row in rows:
        section = row.get("section") if isinstance(row, dict) else None
        index = row.get("index") if isinstance(row, dict) else None
        if (section not in SECTIONS or type(index) is not int
                or not 1 <= index <= min(LIMIT, len(getattr(report, section)))
                or (section, index) in seen):
            issues.append("invalid or duplicate evidence card")
            continue
        seen.add((section, index))
        chosen = {}
        for role in ROLES:
            ids = row.get(role, [])
            if not isinstance(ids, list):
                issues.append(f"{section}[{index}] invalid {role} list")
                continue
            for fid in ids:
                item = fragments.get(fid) if isinstance(fid, str) else None
                if not item:
                    issues.append(f"{section}[{index}] invalid {role} fragment ID")
                    continue
                bv = item["bvid"]
                if bv not in chosen:
                    chosen[bv] = dict(item, role=role)
                elif chosen[bv] and chosen[bv]["role"] != role:
                    chosen[bv] = None
                    issues.append(f"{section}[{index}] conflicting evidence roles")
        items = [item for item in chosen.values() if item]
        if items:
            support = [item for item in items if item["role"] == "support"]
            mids = [report.sources[item["n"] - 1].get("mid") for item in support]
            cards.append(dict(section=section, index=index, items=items, support_count=len(support),
                              up_count=len({mid for mid in mids if mid}), unknown_count=mids.count(None)))
    return cards, issues
