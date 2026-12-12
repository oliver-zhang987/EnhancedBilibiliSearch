"""Extractive evidence selection. No embeddings, model calls or source renumbering."""
from __future__ import annotations

from collections import defaultdict

from ..rank.select import _topic_tokens


def _choose(items, targets, limit, text=str):
    """Reserve the best match for each question, then fill by aggregate overlap."""
    if len(items) <= limit:
        return items
    terms = [set(_topic_tokens(text(item))) for item in items]
    chosen = set()
    for target in targets:
        best = max(range(len(items)), key=lambda i: len(terms[i] & target))
        if terms[best] & target:
            chosen.add(best)
            if len(chosen) == limit:
                break
    all_terms = set().union(*targets)
    for i in sorted(range(len(items)), key=lambda i: -len(terms[i] & all_terms)):
        if len(chosen) == limit:
            break
        chosen.add(i)
    return [item for i, item in enumerate(items) if i in chosen]


def _copy_points(src, dst, field, evidence, indices):
    """Apply the exact same selection to both positionally aligned arrays."""
    dst[field] = [src[field][i] for i in indices]
    if evidence in src:
        matches = [src[evidence][i] for i in indices]
        if any(matches):
            dst[evidence] = matches
        else:
            dst.pop(evidence, None)


def _select_points(src, dst, field, evidence, targets, limit):
    points = src[field]
    indices = _choose(range(len(points)), targets, limit, lambda i: points[i])
    _copy_points(src, dst, field, evidence, indices)


def _facts(video):
    yield video.get("tldr"), None
    for point in video.get("key_points", []):
        yield point, None
    for chapter in video["chapters"]:
        for point in chapter.get("points", []):
            yield point, None if chapter.get("untimed") else chapter["start_sec"]


def _key(point):
    # Preserve numbers, case, punctuation and negations.
    return " ".join(point.split()) if isinstance(point, str) else ""


def compress_evidence(pack, questions=()):
    """Keep the citation namespace intact, including owners outside the top slice."""
    result = {"topic": pack["topic"], "videos": []}
    occurrences = defaultdict(set)
    for v in pack["videos"]:
        for point, sec in _facts(v):
            if _key(point):
                occurrences[_key(point)].add((v["n"], sec))
        focus = questions or v.get("keywords", [])[:3]
        targets = [set(_topic_tokens(str(q))) for q in [*focus, pack["topic"]]]
        selected = _choose(v["chapters"], targets, min(5, max(3, len(questions))),
                           lambda ch: f'{ch["title"]} {ch["points"]}')
        video = {k: v[k] for k in ("n", "bvid", "title", "tldr")}
        _select_points(v, video, "key_points", "key_evidence", targets, 4)
        video["chapters"] = []
        if len(selected) < len(v["chapters"]):
            video["sparse"] = True
        for ch in selected:
            row = {"title": ch["title"], "start_sec": ch["start_sec"]}
            if ch.get("untimed"):
                row["untimed"] = True
            if ch["points"]:
                _select_points(ch, row, "points", "point_evidence", targets, 2)
            video["chapters"].append(row)
        result["videos"].append(video)

    # Only merge facts that survive filtering. Keep chapter attribution when
    # available, otherwise retain the video owner without inventing a time.
    starts = {v["n"]: {ch["start_sec"] for ch in v["chapters"]} for v in result["videos"]}
    shared = {}
    for video in result["videos"]:
        for point, _ in _facts(video):
            key = _key(point)
            refs = occurrences.get(key, set())
            if key in shared or len({n for n, _ in refs}) < 2:
                continue
            sources = {(n, sec) if sec in starts[n] else (n,) for n, sec in refs}
            shared[key] = {"text": point, "sources": [list(s) for s in sorted(sources)]}
    if shared:
        result["shared"] = list(shared.values())
        # Move only selected evidence to its own shared source. The same
        # wording can have different times, passages and scores in each video.
        matches = {}

        def move(owner, field, evidence, ref):
            keep = []
            for i, point in enumerate(owner[field]):
                key = _key(point)
                if key not in shared:
                    keep.append(i)
                elif evidence in owner and owner[evidence][i]:
                    matches.setdefault((key, ref), owner[evidence][i])
            _copy_points(owner, owner, field, evidence, keep)

        for video in result["videos"]:
            n = video["n"]
            if _key(video["tldr"]) in shared:
                del video["tldr"]
            move(video, "key_points", "key_evidence", (n,))
            for ch in video["chapters"]:
                if "points" in ch:
                    ref = (n,) if ch.get("untimed") else (n, ch["start_sec"])
                    move(ch, "points", "point_evidence", ref)
        for key, fact in shared.items():
            rows = [matches.get((key, tuple(ref))) for ref in fact["sources"]]
            if any(rows):
                fact["source_evidence"] = rows
    return result
