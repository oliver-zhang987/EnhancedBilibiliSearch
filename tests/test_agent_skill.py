"""Offline skill contract. All examples and report inputs are synthetic."""
import inspect
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import yaml

from ebsearch import mcp_server
from ebsearch.citation_eval import fixture_summaries
from ebsearch.config import Config
from ebsearch.synthesize.cards import ROLES
from ebsearch.synthesize.report import build_evidence, synthesize

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/bilibili-research"
MAIN = (SKILL / "SKILL.md").read_text()
HTTP = (SKILL / "references/agent-api.md").read_text()
DOCS = (ROOT / "docs/AGENT_API.md").read_text()


def examples(text):
    return [json.loads(block) for block in re.findall(r"```json\n(.*?)\n```", text, re.S)]


def test_discovery_and_progressive_disclosure():
    start, header, body = MAIN.split("---\n", 2)
    assert not start and body.strip()
    fields = yaml.safe_load(header)
    assert set(fields) == {"name", "description"}
    name = fields["name"]
    assert name == SKILL.name and 1 <= len(name) <= 64
    assert re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name)
    description = fields["description"]
    assert isinstance(description, str) and description.strip() and len(description) <= 1024
    assert len(MAIN.splitlines()) < 500
    assert "(references/agent-api.md)" in body


def test_mcp_entry_point_and_parameters():
    command, = re.findall(r"`(ebsearch-[\w-]+)`", MAIN)
    scripts = (ROOT / "pyproject.toml").read_text().split("[project.scripts]\n")[1].split("\n[")[0]
    assert f'{command} = "{mcp_server.__name__}:{mcp_server.main.__name__}"' in scripts.splitlines()
    tool = mcp_server.research_bilibili_topic
    assert f"`{tool.__name__}`" in MAIN
    args, = examples(MAIN)
    signature = inspect.signature(tool)
    signature.bind(**args)
    assert args.keys() == signature.parameters.keys()
    assert 1 <= args["max_videos"] <= min(10, Config.max_videos)


def test_skill_lists_research_costs():
    costs, = re.findall(r"[^。\n]*费用。", MAIN)
    tool_doc = inspect.getdoc(mcp_server.research_bilibili_topic)
    for term, label in (("video summaries", "逐视频摘要"), ("synthesis", "合成"),
                        ("fallback", "回退"), ("expansion", "查询扩展"),
                        ("reranking", "重排"), ("classification", "主题分类")):
        assert term in tool_doc
        assert label in costs
    assert "规划" in costs and "语音识别" in costs


def test_http_examples_and_documented_fields(monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from ebsearch.server import app as server

    schema = server.app.openapi()
    paths = schema["paths"]
    routes = re.findall(r"`(POST|GET) (/[^`]+)`", HTTP)
    assert len(routes) == 3
    search, research = examples(HTTP)
    definitions = examples(DOCS)[-1]
    assert len(definitions) == 2
    for (method, path), model, args, definition in zip(
        routes, (server.AgentSearchRequest, server.AgentResearchRequest), (search, research), definitions
    ):
        assert method == "POST"
        body = paths[path]["post"]["requestBody"]["content"]["application/json"]["schema"]
        assert body["$ref"].endswith("/" + model.__name__)
        fields = schema["components"]["schemas"][model.__name__]["properties"]
        assert args.keys() <= fields.keys()  # extra keys would otherwise be silently ignored
        model(**args)
        documented = definition["input_schema"]["properties"]
        assert documented.keys() <= fields.keys()
        if model is server.AgentResearchRequest:
            assert documented.keys() == fields.keys()
            table = DOCS.split("`POST /research`")[1].split("`GET /research/")[0]
            assert set(re.findall(r"^\| `(\w+)`", table, re.M)) == fields.keys()
    method, poll = routes[-1]
    endpoint = urlsplit(poll)
    assert method == "GET"
    params = paths[endpoint.path]["get"]["parameters"]
    assert parse_qs(endpoint.query).keys() == {p["name"] for p in params if p["in"] == "query"}

    # Replay the documented GET against a completed in-memory job, without starting work.
    data = json.loads((ROOT / "tests/fixtures/excerpts_research.json").read_text())
    assert data["synthetic"]
    rows = fixture_summaries(data)
    report = synthesize(data["topic"], rows, Config(vs_evidence=True, evidence_cards=True),
                        llm_call=lambda *a, **kw: json.dumps(data["synthesis"]))
    job = server._Job("synthetic", data["topic"], owner="agent-synthetic")
    job.status = "done"
    job.result = {"report": report.to_dict(), "markdown": "# synthetic", "n_summarized": 1}
    monkeypatch.setitem(server._JOBS, job.id, job)
    monkeypatch.setenv("EBS_AGENT_KEYS", "synthetic:synthetic")
    auth, = re.findall(r"`(Authorization: [^`]+)`", HTTP)
    header, value = auth.replace("<agent-key>", "synthetic").split(": ")
    client = TestClient(server.app)
    response = client.get(poll.format(job_id=job.id), headers={header: value})
    assert response.status_code == 200
    output = response.json()
    result = output["report"]
    card = result["evidence_cards"][0]
    item = card["items"][0]
    match = build_evidence(data["topic"], rows, vs_evidence=True)["videos"][0]["key_evidence"][1]
    assert match["status"] == "not_found"
    monkeypatch.setattr(server.BilibiliSearchClient, "search_page", lambda *a, **kw: [])
    search_result = client.post(routes[0][1], json=search, headers={header: value}).json()
    assert search_result["results"] == []

    # Check every inline identifier, including dotted paths, against actual outputs.
    known = set(search_result) | set(output) | set(research) | set(ROLES)
    known.update({job.status, match["status"], "pending", "running", "error", "markdown"})
    known.update({mcp_server.research_bilibili_topic.__name__, "ebsearch-mcp"})
    known.update("report." + key for key in result)
    for obj in (result["sources"][0], card, item, item["hits"][0]):
        known.update(obj)
    for env in set(re.findall(r"`(EBS_\w+)`", MAIN + HTTP)):
        attr = env[4:].lower()
        monkeypatch.setenv(env, "3" if attr == "max_videos" else "1")
        assert getattr(Config.from_env(), attr) == (3 if attr == "max_videos" else True)
        known.add(env)
    tokens = set(re.findall(r"`([\w.-]+)`", MAIN + HTTP))
    assert not tokens - known
