"""Local stdio MCP entry point. Only the optional server needs the MCP SDK."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from threading import Event
from typing import Optional

from .config import Config
from .pipeline import research
from .render import render_markdown


async def research_bilibili_topic(topic: str, max_videos: Optional[int] = None) -> str:
    """Research a Bilibili topic and return a cited Markdown report.

    Each call may pay for up to min(EBS_MAX_VIDEOS, 10) video summaries
    (default 4), one synthesis plus a possible fallback, and optional expansion,
    reranking and classification. Set max_videos to lower the limit. Allow
    several minutes. Cancellation or server timeout (default 600s) stops
    new requests. Work already sent to a provider can still incur costs.
    """
    topic = topic.strip()
    if not topic:
        raise ValueError("topic must not be blank")
    cfg = Config.from_env()
    cfg.max_videos = min(cfg.max_videos, 10)
    if cfg.max_videos < 1:
        raise ValueError("EBS_MAX_VIDEOS must be positive")
    if max_videos is not None:
        if not 1 <= max_videos <= cfg.max_videos:
            raise ValueError(f"max_videos must be between 1 and {cfg.max_videos}")
        cfg.max_videos = max_videos

    # The pipeline blocks on search, fan-out and synthesis. Keep stdio responsive.
    cancel_event = Event()
    try:
        result = await asyncio.wait_for(
            asyncio.to_thread(research, topic, cfg, cancel_event=cancel_event),
            timeout=cfg.mcp_timeout_sec,
        )
    except asyncio.CancelledError:
        cancel_event.set()
        raise
    except asyncio.TimeoutError:
        cancel_event.set()
        raise RuntimeError("Research timed out. No further requests will be started.") from None
    except Exception:
        raise RuntimeError("Research failed. Check search and backend configuration.") from None

    # Preserve partial evidence without passing raw provider errors to the model.
    if result.report.cost.get("error"):
        cost = dict(result.report.cost, error="Synthesis failed. Showing source notes only.")
        return render_markdown(replace(result.report, cost=cost))
    return result.markdown


def create_server():
    try:
        from mcp.server.fastmcp import FastMCP
    except ModuleNotFoundError as exc:
        if exc.name != "mcp":
            raise
        raise SystemExit("Use Python 3.10+ and install 'enhanced-bili-search[mcp]'.") from None

    server = FastMCP("EBSearch")
    server.tool(structured_output=False)(research_bilibili_topic)
    return server


def main() -> None:
    create_server().run(transport="stdio")


if __name__ == "__main__":
    main()
