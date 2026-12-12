"""Agent API (/agent/v1/*) for the operator's own LLM agents — fully OFFLINE.

Covers:
  * disabled by default — no EBS_AGENT_KEYS -> 404
  * key auth            — Bearer key from EBS_AGENT_KEYS; user JWTs are rejected
  * search              — trimmed hits, limit, risk-control surfaced as 502,
                          per-key quota
  * research            — waits for the report (markdown / json), async fetch,
                          unmetered, agent history partition, per-key quota
  * isolation           — agents can't read user jobs (404)

research() and the Bilibili client are monkeypatched: NO live calls.

Run:  PYTHONPATH=. python -m pytest tests/test_agent_api.py -q
"""
from __future__ import annotations

import importlib
import time
import types

import pytest

pytest.importorskip("fastapi.testclient")
from fastapi.testclient import TestClient  # noqa: E402

from ebsearch.models import VideoHit  # noqa: E402

KEY_A = "eba_test_key_alpha"
KEY_B = "eba_test_key_beta"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTH_DB_PATH", str(tmp_path / "users.db"))
    monkeypatch.setenv("AUTH_JWT_SECRET", "test-secret")
    monkeypatch.setenv("EBS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("EBS_AGENT_KEYS", f"laptop:{KEY_A},claude:{KEY_B}")
    monkeypatch.setenv("EBS_AGENT_SEARCHES_PER_HOUR", "3")
    monkeypatch.setenv("EBS_AGENT_REPORTS_PER_HOUR", "2")
    from ebsearch import account
    account.reload_settings()
    account.init_db()
    account.create_invite_code("WELCOME", credits=200, max_uses=100)
    return account


def _fake_research(topic, cfg=None, *, logger=None, cancel_event=None):
    report = types.SimpleNamespace(to_dict=lambda: {"topic": topic, "generated_at": "now",
                                                    "report_type": "general"})
    return types.SimpleNamespace(markdown="# %s report" % topic, report=report,
                                 n_candidates=10, n_selected=4, n_summarized=4, stages={})


def _hits():
    return [VideoHit(bvid="BV_SYNTH_AGENT", aid=1, title="高斯泼溅入门", author="UP甲", mid=9,
                     play=12345, danmaku=67, favorites=89, review=10, pubdate=1767225600,
                     duration_sec=600, description="简介", tags=["3D"], typename="科学科普",
                     rank_score=0.0, hit_columns=["title"], pic="http://pic",
                     url="https://www.bilibili.com/video/BV_SYNTH_AGENT")] * 5


@pytest.fixture()
def app_mod(env, monkeypatch):
    from ebsearch.server import app as app_mod
    importlib.reload(app_mod)
    monkeypatch.setattr(app_mod, "research", _fake_research)
    monkeypatch.setattr(app_mod.BilibiliSearchClient, "search_page",
                        lambda self, q, order="totalrank", duration=0, page=1: _hits())
    return app_mod


@pytest.fixture()
def client(app_mod):
    return TestClient(app_mod.create_app())


def _agent(key=KEY_A):
    return {"Authorization": "Bearer " + key}


# --------------------------------------------------------------------------- #
# Auth
# --------------------------------------------------------------------------- #
def test_agent_api_disabled_without_keys(client, monkeypatch):
    monkeypatch.delenv("EBS_AGENT_KEYS")
    assert client.post("/agent/v1/search", json={"query": "x"},
                       headers=_agent()).status_code == 404


def test_bad_key_and_user_jwt_are_401(client):
    assert client.post("/agent/v1/search", json={"query": "x"}).status_code == 401
    assert client.post("/agent/v1/search", json={"query": "x"},
                       headers=_agent("nope")).status_code == 401
    token = client.post("/api/auth/activate", json={"code": "WELCOME"}).json()["token"]
    assert client.post("/agent/v1/search", json={"query": "x"},
                       headers=_agent(token)).status_code == 401


# --------------------------------------------------------------------------- #
# Search
# --------------------------------------------------------------------------- #
def test_search_returns_trimmed_hits(client):
    r = client.post("/agent/v1/search", json={"query": "高斯泼溅", "limit": 2}, headers=_agent())
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["query"] == "高斯泼溅" and len(body["results"]) == 2
    hit = body["results"][0]
    assert hit["bvid"] == "BV_SYNTH_AGENT" and hit["comments"] == 10
    assert hit["pubdate"] == "2026-01-01"
    for dropped in ("aid", "mid", "pic", "rank_score", "hit_columns"):
        assert dropped not in hit


def test_search_refusal_is_502(client, app_mod, monkeypatch):
    def refuse(self, *a, **k):
        raise RuntimeError("bilibili search refused: risk-control challenge (v_voucher)")
    monkeypatch.setattr(app_mod.BilibiliSearchClient, "search_page", refuse)
    r = client.post("/agent/v1/search", json={"query": "x"}, headers=_agent())
    assert r.status_code == 502 and "v_voucher" in r.json()["detail"]


def test_search_validation(client):
    assert client.post("/agent/v1/search", json={"query": "  "},
                       headers=_agent()).status_code == 400
    assert client.post("/agent/v1/search", json={"query": "x", "order": "bogus"},
                       headers=_agent()).status_code == 422


def test_search_quota_per_key(client):
    for _ in range(3):
        assert client.post("/agent/v1/search", json={"query": "x"},
                           headers=_agent()).status_code == 200
    assert client.post("/agent/v1/search", json={"query": "x"},
                       headers=_agent()).status_code == 429
    assert client.post("/agent/v1/search", json={"query": "x"},
                       headers=_agent(KEY_B)).status_code == 200


# --------------------------------------------------------------------------- #
# Research
# --------------------------------------------------------------------------- #
def test_research_waits_and_returns_markdown(client, app_mod):
    r = client.post("/agent/v1/research", json={"topic": "主题", "wait": 10}, headers=_agent())
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "done" and body["markdown"] == "# 主题 report"
    assert body["n_summarized"] == 4 and "report" not in body
    job = app_mod._JOBS[body["job_id"]]
    assert job.user_id is None and job.charged == 0          # unmetered
    assert job.owner == "agent-laptop"                       # own history partition


def test_research_async_fetch_json(client):
    r = client.post("/agent/v1/research", json={"topic": "主题", "wait": 0}, headers=_agent())
    job_id = r.json()["job_id"]
    for _ in range(50):
        got = client.get(f"/agent/v1/research/{job_id}?format=json&wait=1",
                         headers=_agent(KEY_B)).json()
        if got["status"] == "done":
            break
        time.sleep(0.05)
    assert got["status"] == "done"
    assert got["report"]["topic"] == "主题" and "markdown" not in got


def test_research_quota_per_key(client):
    for _ in range(2):
        assert client.post("/agent/v1/research", json={"topic": "t", "wait": 0},
                           headers=_agent()).status_code == 200
    assert client.post("/agent/v1/research", json={"topic": "t", "wait": 0},
                       headers=_agent()).status_code == 429


def test_agent_cannot_read_user_jobs(client):
    token = client.post("/api/auth/activate", json={"code": "WELCOME"}).json()["token"]
    r = client.post("/api/research", json={"topic": "用户的"},
                    headers={"Authorization": "Bearer " + token})
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    assert client.get(f"/agent/v1/research/{job_id}", headers=_agent()).status_code == 404


# --------------------------------------------------------------------------- #
# BilibiliSearchClient.search_page (the real method; only the HTTP is faked)
# --------------------------------------------------------------------------- #
def _client_returning(monkeypatch, payload):
    from ebsearch.config import Config
    from ebsearch.search.client import BilibiliSearchClient
    c = BilibiliSearchClient(Config.from_env())
    monkeypatch.setattr(c, "_search_raw", lambda *a, **k: payload)
    return c


def test_search_page_parses_rows(monkeypatch):
    row = {"bvid": "BV_SYNTH_AGENT", "aid": 1, "title": "<em class=\"keyword\">高斯</em>泼溅",
           "duration": "10:00", "play": 5, "tag": "3D,建模"}
    hits = _client_returning(monkeypatch, {"code": 0, "data": {"result": [row, {"bvid": ""}]}}) \
        .search_page("高斯泼溅")
    assert [h.bvid for h in hits] == ["BV_SYNTH_AGENT"]        # junk row dropped
    assert hits[0].title == "高斯泼溅" and hits[0].duration_sec == 600


def test_search_page_raises_on_voucher_and_error_codes(monkeypatch):
    with pytest.raises(RuntimeError, match="v_voucher"):
        _client_returning(monkeypatch, {"code": 0, "data": {"v_voucher": "voucher_x"}}) \
            .search_page("x")
    with pytest.raises(RuntimeError, match="-412"):
        _client_returning(monkeypatch, {"code": -412, "message": "请求被拦截"}).search_page("x")
    assert _client_returning(monkeypatch, {"code": 0, "data": {"result": []}}) \
        .search_page("x") == []                               # genuinely no results
