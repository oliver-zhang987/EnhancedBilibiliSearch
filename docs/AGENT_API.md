# Agent API — EBSearch

All examples are synthetic. Replace the example origin with your trusted deployment.

A private API for the operator's own LLM agents: raw Bilibili search, and full
multi-video research reports.

- Base URL: `https://search.example.invalid/agent/v1`
- Auth: `Authorization: Bearer <EBS_AGENT_KEY>` — keys are configured server-side in
  `EBS_AGENT_KEYS` (`name:key,...`). User
  login tokens are **not** accepted here.
- Not metered against credits. Per-key caps: `EBS_AGENT_SEARCHES_PER_HOUR`
  (default 120) and `EBS_AGENT_REPORTS_PER_HOUR` (default 20) → HTTP 429.

## `POST /search` — one raw search page (fast, no LLM)

| field | type | default | notes |
|---|---|---|---|
| `query` | string | — | search keywords |
| `order` | `totalrank` \| `click` \| `pubdate` \| `dm` \| `stow` | `totalrank` | relevance / views / newest / danmaku / favorites |
| `duration` | int 0–4 | 0 | 0 all, 1 <10 min, 2 10–30, 3 30–60, 4 >60 |
| `page` | int 1–50 | 1 | |
| `limit` | int 1–20 | 20 | trim results to save tokens |

```json
{"query": "3D高斯泼溅", "page": 1, "results": [
  {"bvid": "BV…", "url": "https://www.bilibili.com/video/BV…", "title": "…", "author": "…",
   "duration_sec": 600, "pubdate": "2026-04-12", "play": 14520, "danmaku": 67,
   "favorites": 89, "comments": 10, "typename": "科学科普", "tags": ["…"], "description": "…"}
]}
```

HTTP 502 means Bilibili refused the search (e.g. a `v_voucher` risk-control
challenge — usually the server's cookies need a fresh login).

## `POST /research` — full report (~1–3 min)

Searches, ranks, summarizes the top videos and synthesizes one cited report.
Blocks up to `wait` seconds.

| field | type | default | notes |
|---|---|---|---|
| `topic` | string | — | research topic |
| `max_videos` | int 1–10 | server default (4) | videos to summarize |
| `duration_filter` | int | server default | same buckets as `/search` `duration` |
| `allow_asr` | bool | server default | transcribe when human subtitles are unavailable, including AI-only captions |
| `prefer_recent` | bool | `EBS_PREFER_RECENT` (false) | reserve at most one place for a relevant candidate from the last 30 days |
| `evidence_cards` | bool | `EBS_EVIDENCE_CARDS` (false) | request timed evidence for consensus and disagreements |
| `wait` | int 0–280 | 240 | seconds to block; `0` returns the `job_id` at once |
| `format` | `"markdown"` \| `"json"` | `"markdown"` | rendered report vs. structured report dict |

Omit `max_videos`, `duration_filter`, `allow_asr`, `prefer_recent` or `evidence_cards` to inherit
the corresponding server environment setting. An explicit value overrides it for this job,
including `false`. The video limit is clamped to 1–10. `EBS_VS_EVIDENCE` is a separate
server-only setting for [retrieved excerpts](video-evidence.md).

The response contains only the fields applicable to its status and format.

```text
{"job_id": "…", "topic": "…", "status": "done",          // pending | running | done | error
 "n_candidates": 39, "n_selected": 3, "n_summarized": 3,
 "markdown": "# … — 多视频综合报告 …",                    // format=markdown
 "report": {"topic": "…", "report_type": "how_to", …},   // format=json
 "progress": ["…"],                                       // while pending/running
 "error": "…"}                                            // status=error only
```

## `GET /research/{job_id}`

Fetch a report that was still running. Query params: `wait` (0–280), `format`.
Reports are also saved to the server's history under `agent-<name>`.

## Example

```bash
# Provide EBS_AGENT_URL (including /agent/v1) and EBS_AGENT_KEY securely.
curl -s -X POST "$EBS_AGENT_URL/search" \
  -H "Authorization: Bearer $EBS_AGENT_KEY" -H 'Content-Type: application/json' \
  -d '{"query":"3D高斯泼溅","limit":5}'
```

## Tool definitions (function calling)

These are examples for HTTP adapters. The local stdio MCP server exposes only
`research_bilibili_topic` with `topic` and optional `max_videos`. See the
[portable skill](../skills/bilibili-research/SKILL.md) for routing and interpretation.

```json
[
  {
    "name": "search_bilibili",
    "description": "Search Bilibili videos. Returns up to 20 results with title, URL, uploader, duration, publish date and view/favorite/comment counts. Fast (~2s), no summarization.",
    "input_schema": {
      "type": "object",
      "properties": {
        "query": {"type": "string"},
        "order": {"type": "string", "enum": ["totalrank", "click", "pubdate", "dm", "stow"], "description": "totalrank=relevance, click=most viewed, pubdate=newest"},
        "limit": {"type": "integer", "minimum": 1, "maximum": 20}
      },
      "required": ["query"]
    }
  },
  {
    "name": "research_bilibili_topic",
    "description": "Write a cited research report on a topic from the most relevant Bilibili videos (searches, picks the best videos, summarizes each, synthesizes). Slow: 1-3 minutes.",
    "input_schema": {
      "type": "object",
      "properties": {
        "topic": {"type": "string"},
        "max_videos": {"type": "integer", "minimum": 1, "maximum": 10},
        "duration_filter": {"type": "integer"},
        "prefer_recent": {"type": "boolean"},
        "evidence_cards": {"type": "boolean"},
        "allow_asr": {"type": "boolean"},
        "wait": {"type": "integer", "minimum": 0, "maximum": 280},
        "format": {"type": "string", "enum": ["markdown", "json"]}
      },
      "required": ["topic"]
    }
  }
]
```

If `/research` returns `status` `pending`/`running`, call
`GET /research/{job_id}?wait=240` until it is `done` or `error`.
