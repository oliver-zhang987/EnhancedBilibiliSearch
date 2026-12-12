"""Per-user history persistence + endpoints (offline; storage redirected to tmp).

History is partitioned by the authenticated user's id (access-code accounts),
not by the old X-Client-Id header. Unique coverage kept from the original file:
cross-user delete protection and the path-traversal id guard.
"""
import pytest

pytest.importorskip("fastapi", exc_type=ImportError)
from fastapi.testclient import TestClient  # noqa: E402


def _setup(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTH_DB_PATH", str(tmp_path / "users.db"))
    monkeypatch.setenv("AUTH_JWT_SECRET", "test-secret")
    from ebsearch import account
    account.reload_settings()
    account.init_db()
    account.create_invite_code("WELCOME", credits=1000, max_uses=100)

    from ebsearch.server import app as appmod
    monkeypatch.setattr(appmod, "_HIST_ROOT", tmp_path / "history")
    client = TestClient(appmod.create_app())

    def auth():
        r = client.post("/api/auth/activate", json={"code": "WELCOME"})
        assert r.status_code == 200, r.text
        d = r.json()
        return {"Authorization": "Bearer " + d["token"]}, d["user"]["id"]

    return appmod, client, auth


def test_history_roundtrip_and_isolation(tmp_path, monkeypatch):
    appmod, client, auth = _setup(tmp_path, monkeypatch)
    ha, uid_a = auth()
    hb, _ = auth()

    # save a report owned by user A (owner = str(user_id), as _run_job does)
    job = appmod._Job("abc123", "测试主题", owner=str(uid_a), user_id=uid_a)
    appmod._hist_save(job, {
        "markdown": "# 报告\n内容",
        "report": {"generated_at": "2026-01-01T00:00:00+00:00"},
        "n_candidates": 10, "n_selected": 3, "n_summarized": 3,
    })

    # user A sees it
    lst = client.get("/api/history", headers=ha).json()
    assert any(it["id"] == "abc123" and it["topic"] == "测试主题" for it in lst)
    saved = client.get("/api/history/abc123", headers=ha).json()
    assert saved["markdown"] == "# 报告\n内容"
    assert 'title: "测试主题"' in saved["obsidian_frontmatter"]
    assert 'generated_at: "2026-01-01T00:00:00+00:00"' in saved["obsidian_frontmatter"]

    # user B must NOT see or fetch user A's report (the whole point)
    assert client.get("/api/history", headers=hb).json() == []
    assert client.get("/api/history/abc123", headers=hb).status_code == 404
    # ...and can't delete it either
    client.delete("/api/history/abc123", headers=hb)
    assert client.get("/api/history/abc123", headers=ha).status_code == 200

    # user A can delete their own
    assert client.delete("/api/history/abc123", headers=ha).json()["ok"] is True
    assert client.get("/api/history/abc123", headers=ha).status_code == 404


def test_history_id_guard(tmp_path, monkeypatch):
    _, client, auth = _setup(tmp_path, monkeypatch)
    h, _ = auth()
    assert client.get("/api/history/..%2f..%2fetc%2fpasswd", headers=h).status_code in (400, 404)
    assert client.get("/api/history/not_there", headers=h).status_code == 404
    # unauthenticated history access is rejected outright
    assert client.get("/api/history").status_code == 401


def test_history_handles_unpaired_surrogate(tmp_path, monkeypatch):
    appmod, client, auth = _setup(tmp_path, monkeypatch)
    headers, uid = auth()
    topic = "题\ud800\uffff"
    job = appmod._Job("abc", topic, owner=str(uid), user_id=uid)
    appmod._hist_save(job, {"markdown": "# " + topic, "report": {"topic": topic}})
    assert client.get("/api/history", headers=headers).json()[0]["topic"] == topic
    saved = client.get("/api/history/abc", headers=headers).json()
    assert saved["markdown"] == "# " + topic
    assert r"\ud800\uffff" in saved["obsidian_frontmatter"]


def test_compare_history_is_owned_read_only_and_unmetered(tmp_path, monkeypatch):
    from ebsearch import account, llm, pipeline

    appmod, client, auth = _setup(tmp_path, monkeypatch)
    headers, user = auth()
    other_headers, other = auth()

    def save(key, bvs, claim="", owner=user, topic="灯箱", **cost):
        job = appmod._Job(key, topic, owner=str(owner), user_id=owner)
        appmod._hist_save(job, {
            "report": {"topic": topic, "sources": [{"bvid": bv} for bv in bvs],
                       "consensus": [claim], "cost": cost},
            "n_summarized": len(bvs), "markdown": "存档",
        })

    save("old", ["BVA", "BVB", "BVC"], "暗室建议开启渐暗[1][2]。")
    save("new", ["BVB", "BVD", "BVA"], "暗室不建议开启渐暗[3][1]。")
    save("renumber", ["BVC", "BVB", "BVA"], "暗室建议开启渐暗[2][3]。")
    save("foreign", ["BVC"], owner=other)
    save("cancelled", ["BVA"], cancelled=True)
    save("error", ["BVA"], error="incomplete")
    save("empty", [])
    save("different", ["BVA"], topic="其他")

    def forbidden(*args, **kwargs):
        pytest.fail("comparison must only read history")

    for module, names in [(appmod, ("research", "_credits_deduct", "_credits_refund", "_hist_save")),
                          (pipeline, ("BilibiliSearchClient", "summarize_selected", "synthesize")),
                          (llm, ("chat", "planning_chat")), (appmod._EXECUTOR, ("submit",))]:
        for name in names:
            monkeypatch.setattr(module, name, forbidden)
    balance = account.balance(user)

    def compare(a, b, h=headers):
        return client.get(f"/api/history/{a}/compare/{b}", headers=h)

    assert compare("old", "new", {}).status_code == 401
    for a, b, h in [("old", "foreign", headers), ("foreign", "old", headers),
                    ("old", "new", other_headers), ("old", "index", headers),
                    ("old", "missing", headers), ("old", "..%2fnew", headers)]:
        assert compare(a, b, h).status_code == 404
    for key, message in [("old", "不同"), ("different", "同一主题"), ("cancelled", "取消"),
                         ("empty", "空报告"), ("error", "未成功")]:
        response = compare("old", key)
        assert response.status_code == 400 and message in response.json()["detail"]
    assert compare("old", "renumber").json() == {"added": [], "no_longer_cited": [], "changes": []}
    diff = compare("old", "new").json()
    assert [s["bvid"] for s in diff["added"]] == ["BVD"]
    assert [s["bvid"] for s in diff["no_longer_cited"]] == ["BVC"]
    change, = diff["changes"]
    assert change["before"]["text"] == "暗室建议开启渐暗[1][2]。"
    assert change["after"]["text"] == "暗室不建议开启渐暗[3][1]。"
    for version, nums in [("before", [1, 2]), ("after", [3, 1])]:
        assert [(r["n"], r["bvid"]) for r in change[version]["references"]] == list(zip(nums, ["BVA", "BVB"]))
    assert account.balance(user) == balance
