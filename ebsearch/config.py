"""Configuration knobs (env-driven). Defaults chosen to be cost-conservative.

Per the design: subtitles are preferred (cheap), ASR is opt-in, and only the final
synthesis uses the stronger model (deepseek-v4-pro). N and the ASR policy are tunable
so we can compare tradeoffs during development.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default)


def _bool(key: str, default: bool) -> bool:
    v = os.environ.get(key)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


def _int(key: str, default: int) -> int:
    try:
        return int(os.environ.get(key, str(default)))
    except ValueError:
        return default


@dataclass
class Config:
    # --- AIVideoSummary backend (reused over HTTP for per-video summaries) ---
    backend_url: str = "http://127.0.0.1:8010"   # co-located with the China backend
    backend_api_key: Optional[str] = None         # matches backend VS_API_KEY

    # --- Synthesis LLM (the one "stronger" call; OpenAI-compatible) ---
    synth_model: str = "deepseek-v4-pro"
    llm_api_key: Optional[str] = None
    llm_base_url: str = "https://api.deepseek.com"
    # Synthesis can use a different provider/credentials and route via a forward
    # proxy (e.g. Groq's gpt-oss-120b through the overseas relay). Falls back to the
    # llm_* values above when unset. rerank/expand always use llm_* directly.
    synth_base_url: Optional[str] = None   # default: llm_base_url
    synth_api_key: Optional[str] = None    # default: llm_api_key
    synth_proxy: Optional[str] = None      # e.g. http://host:port (CONNECT tunnel)
    # Model used when a separate synth provider fails and synthesis falls back to
    # llm_*. Default: deepseek-v4-pro on DeepSeek, else rerank_model (see llm.py).
    synth_fallback_model: Optional[str] = None

    # --- Bilibili search ---
    cookies_file: Optional[str] = None            # Netscape cookies (buvid3/SESSDATA)
    search_order: str = "totalrank"               # relevance by default
    duration_filter: int = 2                       # 0 all,1 <10m,2 10-30m,3 30-60m,4 >60m
    tids: int = 0                                  # 0 = all partitions

    # --- Selection / cost gates (tunable; compared during dev) ---
    max_videos: int = 4                            # videos summarized per topic (matches the UI default; dropdown offers more)
    candidate_pages: int = 2                       # search pages to pull before re-ranking
    allow_asr: bool = False                        # subtitle-only by default (cheapest)
    min_play: int = 1000                           # drop near-zero-view results
    min_duration_sec: int = 120                    # drop clips/shorts
    max_duration_sec: int = 3600                   # drop multi-hour course compilations
    allow_llm_rerank: bool = False                 # optional cheap-LLM rerank of survivors

    # --- query strategy (see search/query.py); biggest free win is the duration filter ---
    query_suggest: bool = False                    # B站 suggest to normalize the query (cheap)
    query_expand: bool = False                     # LLM query expansion (best precision upgrade)
    query_expand_pages: int = 1                    # pages per expansion variant (keep small)
    query_multi_order: bool = False                # also order=click (off: drifts off-topic)
    rerank_model: str = "deepseek-v4-flash"        # cheap model for rerank/expansion

    mcp_timeout_sec: int = 600

    # --- IO ---
    cache_dir: str = ".cache"
    request_delay_sec: float = 1.0                 # throttle search to avoid risk control

    prefer_recent: bool = False
    evidence_cards: bool = False
    compress_evidence: bool = False
    query_plan: bool = False  # one cheap call instead of query expansion
    vs_evidence: bool = False

    @classmethod
    def from_env(cls) -> "Config":
        from .llm import default_model

        # Model defaults follow the provider: unset model vars on a DashScope
        # base resolve to Qwen, never to a DeepSeek name sent with an Aliyun key.
        llm_base_url = _env("EBS_LLM_BASE_URL", cls.llm_base_url)
        synth_base_url = _env("EBS_SYNTH_BASE_URL") or None
        return cls(
            backend_url=_env("EBS_BACKEND_URL", cls.backend_url),
            backend_api_key=_env("EBS_BACKEND_API_KEY") or None,
            synth_model=_env("EBS_SYNTH_MODEL")
            or default_model(synth_base_url or llm_base_url, cls.synth_model),
            llm_api_key=_env("EBS_LLM_API_KEY") or None,
            llm_base_url=llm_base_url,
            synth_base_url=synth_base_url,
            synth_api_key=_env("EBS_SYNTH_API_KEY") or None,
            synth_proxy=_env("EBS_SYNTH_PROXY") or None,
            synth_fallback_model=_env("EBS_SYNTH_FALLBACK_MODEL") or None,
            cookies_file=_env("EBS_COOKIES_FILE") or None,
            search_order=_env("EBS_SEARCH_ORDER", cls.search_order),
            duration_filter=_int("EBS_DURATION_FILTER", cls.duration_filter),
            tids=_int("EBS_TIDS", cls.tids),
            max_videos=_int("EBS_MAX_VIDEOS", cls.max_videos),
            candidate_pages=_int("EBS_CANDIDATE_PAGES", cls.candidate_pages),
            allow_asr=_bool("EBS_ALLOW_ASR", cls.allow_asr),
            min_play=_int("EBS_MIN_PLAY", cls.min_play),
            min_duration_sec=_int("EBS_MIN_DURATION_SEC", cls.min_duration_sec),
            max_duration_sec=_int("EBS_MAX_DURATION_SEC", cls.max_duration_sec),
            allow_llm_rerank=_bool("EBS_ALLOW_LLM_RERANK", cls.allow_llm_rerank),
            query_suggest=_bool("EBS_QUERY_SUGGEST", cls.query_suggest),
            prefer_recent=_bool("EBS_PREFER_RECENT", cls.prefer_recent),
            vs_evidence=_bool("EBS_VS_EVIDENCE", cls.vs_evidence),
            evidence_cards=_bool("EBS_EVIDENCE_CARDS", cls.evidence_cards),
            compress_evidence=_bool("EBS_COMPRESS_EVIDENCE", cls.compress_evidence),
            query_plan=_bool("EBS_QUERY_PLAN", cls.query_plan),
            query_expand=_bool("EBS_QUERY_EXPAND", cls.query_expand),
            query_expand_pages=_int("EBS_QUERY_EXPAND_PAGES", cls.query_expand_pages),
            query_multi_order=_bool("EBS_QUERY_MULTI_ORDER", cls.query_multi_order),
            rerank_model=_env("EBS_RERANK_MODEL") or default_model(llm_base_url, cls.rerank_model),
            mcp_timeout_sec=max(1, _int("EBS_MCP_TIMEOUT_SEC", cls.mcp_timeout_sec)),
            cache_dir=_env("EBS_CACHE_DIR", cls.cache_dir),
        )
