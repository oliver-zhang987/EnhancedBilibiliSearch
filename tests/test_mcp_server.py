"""Offline MCP tests. The protocol test uses the optional SDK in memory."""
import asyncio
from unittest.mock import Mock

import pytest

from ebsearch import mcp_server
from ebsearch.models import TopicReport
from ebsearch.pipeline import ResearchResult


@pytest.fixture
def run_research(monkeypatch):
    monkeypatch.setenv("EBS_MAX_VIDEOS", "4")
    monkeypatch.setenv("EBS_LLM_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    monkeypatch.delenv("EBS_SYNTH_MODEL", raising=False)
    monkeypatch.delenv("EBS_SYNTH_BASE_URL", raising=False)
    report = TopicReport(topic="向量数据库")
    run = Mock(return_value=ResearchResult(report.topic, report, "# 综述 [1](url)"))
    monkeypatch.setattr(mcp_server, "research", run)
    return run


def test_reuses_pipeline_and_isolates_call_settings(run_research):
    for limit in (2, None):
        text = asyncio.run(mcp_server.research_bilibili_topic(" 向量数据库 ", limit))
        assert text == "# 综述 [1](url)"
        topic, cfg = run_research.call_args.args
        assert topic == "向量数据库"
        assert cfg.max_videos == (limit or 4)
        assert cfg.synth_model == "qwen3.7-flash"
    assert run_research.call_count == 2


@pytest.mark.parametrize("topic,limit", [("  ", 1), ("RAG", 0), ("RAG", 5)])
def test_invalid_input_never_starts_research(run_research, topic, limit):
    with pytest.raises(ValueError):
        asyncio.run(mcp_server.research_bilibili_topic(topic, limit))
    run_research.assert_not_called()


def test_errors_do_not_expose_provider_details(run_research):
    result = run_research.return_value
    result.report.cost = {"error": "private upstream details"}
    result.report.sources = [{"bvid": "BV1example"}]
    result.markdown = "private upstream details"
    partial = asyncio.run(mcp_server.research_bilibili_topic("RAG"))
    assert "BV1example" in partial and "private" not in partial
    run_research.side_effect = OSError("private upstream details")
    with pytest.raises(RuntimeError, match="Research failed") as exc:
        asyncio.run(mcp_server.research_bilibili_topic("RAG"))
    assert "private" not in str(exc.value)


def test_protocol_discovery_and_call(run_research):
    pytest.importorskip("mcp")
    from mcp.shared.memory import create_connected_server_and_client_session

    async def exercise():
        async with create_connected_server_and_client_session(mcp_server.create_server()) as client:
            tool, = (await client.list_tools()).tools
            assert tool.name == "research_bilibili_topic"
            assert tool.inputSchema["required"] == ["topic"]
            bad = await client.call_tool(tool.name, {"topic": " "})
            assert bad.isError
            run_research.assert_not_called()
            good = await client.call_tool(tool.name, {"topic": "向量数据库", "max_videos": 2})
            assert not good.isError
            assert good.content[0].text == run_research.return_value.markdown
            assert run_research.call_args.args[1].max_videos == 2

    asyncio.run(exercise())


def test_server_limit_cannot_exceed_ten(run_research, monkeypatch):
    monkeypatch.setenv("EBS_MAX_VIDEOS", "99")
    asyncio.run(mcp_server.research_bilibili_topic("RAG"))
    assert run_research.call_args.args[1].max_videos == 10
    with pytest.raises(ValueError):
        asyncio.run(mcp_server.research_bilibili_topic("RAG", 11))
    monkeypatch.setenv("EBS_MAX_VIDEOS", "-1")
    with pytest.raises(ValueError):
        asyncio.run(mcp_server.research_bilibili_topic("RAG"))
    run_research.assert_called_once()


@pytest.mark.parametrize("timeout", [False, True])
def test_cancel_or_server_timeout_signals_worker(run_research, monkeypatch, timeout):
    from threading import Event

    started, stopped = Event(), Event()

    def worker(topic, cfg, *, cancel_event):
        started.set()
        if cancel_event.wait(4):
            stopped.set()

    run_research.side_effect = worker
    monkeypatch.setenv("EBS_MCP_TIMEOUT_SEC", "1" if timeout else "600")

    async def exercise():
        task = asyncio.create_task(mcp_server.research_bilibili_topic("RAG"))
        assert await asyncio.to_thread(started.wait, 2)
        if timeout:
            with pytest.raises(RuntimeError, match="timed out"):
                await task
        else:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert await asyncio.to_thread(stopped.wait, 2)

    asyncio.run(exercise())


def test_sdk_cancel_notification_reaches_worker(run_research):
    pytest.importorskip("mcp")
    from threading import Event
    from mcp import types
    from mcp.server.lowlevel.server import request_ctx
    from mcp.shared.exceptions import McpError
    from mcp.shared.memory import create_connected_server_and_client_session

    async def exercise():
        loop = asyncio.get_running_loop()
        started, stopped = loop.create_future(), Event()

        def worker(topic, cfg, *, cancel_event):
            loop.call_soon_threadsafe(started.set_result, request_ctx.get().request_id)
            if cancel_event.wait(4):
                stopped.set()

        run_research.side_effect = worker
        async with create_connected_server_and_client_session(mcp_server.create_server()) as client:
            task = asyncio.create_task(client.call_tool("research_bilibili_topic", {"topic": "RAG"}))
            request_id = await asyncio.wait_for(started, 2)
            await client.send_notification(types.ClientNotification(
                types.CancelledNotification(params=types.CancelledNotificationParams(requestId=request_id))
            ))
            with pytest.raises(McpError, match="cancelled"):
                await asyncio.wait_for(task, 2)
            assert await asyncio.to_thread(stopped.wait, 2)

    asyncio.run(exercise())
