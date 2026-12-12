"""Qwen (Aliyun DashScope) provider support — fully OFFLINE.

Covers:
  * raw JSON payload  — DashScope gets enable_thinking=false (direct + proxy paths);
                        DeepSeek gets no Qwen-only field
  * config defaults   — unset model vars on a DashScope base resolve to Qwen
  * synth fallback    — never pairs deepseek-v4-pro with DashScope credentials
  * cost block        — names the model that actually answered, with tokens
  * SDK default call  — report._default_llm_call passes extra_body to DashScope only

urllib / http.client / openai are monkeypatched: NO live calls.

Run:  PYTHONPATH=. python -m pytest tests/test_llm_provider_qwen.py -q
"""
from __future__ import annotations

import json
import sys
import types

import pytest

from ebsearch import llm
from ebsearch.config import Config
from tests.test_synthesize import TOPIC, _summaries

DASHSCOPE = "https://dashscope.aliyuncs.com/compatible-mode/v1"
DEEPSEEK = "https://api.deepseek.com"
_LLM_VARS = ("EBS_LLM_BASE_URL", "EBS_SYNTH_MODEL", "EBS_RERANK_MODEL", "EBS_SYNTH_BASE_URL",
             "EBS_SYNTH_API_KEY", "EBS_SYNTH_PROXY", "EBS_SYNTH_FALLBACK_MODEL")


def _resp(content='{"ok": true}', model="m"):
    return {"model": model, "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": 21, "completion_tokens": 4}}


@pytest.fixture()
def captured(monkeypatch):
    """Capture urllib requests made by llm.chat (direct path)."""
    seen = []

    class _R:
        def __init__(self, data):
            self._d = data

        def read(self):
            return json.dumps(self._d).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def _urlopen(req, timeout=None):
        seen.append({"url": req.full_url, "body": json.loads(req.data.decode())})
        return _R(_resp())

    monkeypatch.setattr(llm.urllib.request, "urlopen", _urlopen)
    return seen


@pytest.fixture()
def clean_env(monkeypatch):
    for k in _LLM_VARS:
        monkeypatch.delenv(k, raising=False)
    return monkeypatch


# --------------------------------------------------------------------------- #
# Payload
# --------------------------------------------------------------------------- #
def test_dashscope_payload_disables_thinking(captured):
    usage = {}
    out = llm.chat("s", "u", model="qwen3.7-flash", base_url=DASHSCOPE, api_key="k", usage=usage)
    assert out == '{"ok": true}'
    req = captured[0]
    assert req["url"] == DASHSCOPE + "/chat/completions"
    assert req["body"]["enable_thinking"] is False
    assert req["body"]["model"] == "qwen3.7-flash"
    assert usage == {"model": "qwen3.7-flash", "input_tokens": 21, "output_tokens": 4}


def test_deepseek_payload_has_no_qwen_field(captured):
    llm.chat("s", "u", model="deepseek-v4-pro", base_url=DEEPSEEK, api_key="k")
    assert "enable_thinking" not in captured[0]["body"]


def test_proxy_path_payload_disables_thinking(monkeypatch):
    sent = {}

    class _Conn:
        def __init__(self, *a, **kw):
            pass

        def set_tunnel(self, host, port):
            sent["tunnel"] = host

        def request(self, method, path, body=None, headers=None):
            sent["body"] = json.loads(body.decode())

        def getresponse(self):
            return types.SimpleNamespace(status=200, read=lambda: json.dumps(_resp()).encode())

        def close(self):
            pass

    import http.client
    monkeypatch.setattr(http.client, "HTTPSConnection", _Conn)
    llm.chat("s", "u", model="qwen3.7-flash", base_url=DASHSCOPE, api_key="k",
             proxy="http://127.0.0.1:1")
    assert sent["tunnel"] == "dashscope.aliyuncs.com"
    assert sent["body"]["enable_thinking"] is False


def test_rerank_expand_classify_callers_use_qwen(captured):
    cfg = Config(llm_api_key="k", llm_base_url=DASHSCOPE, rerank_model="qwen3.7-flash",
                 synth_model="qwen3.7-flash")
    llm.rerank_caller(cfg)("p")
    llm.expand_caller(cfg)("s", "u")  # expansion + query classification
    llm.synth_caller(cfg)("s", "u")
    assert [r["body"]["model"] for r in captured] == ["qwen3.7-flash"] * 3
    assert all(r["body"]["enable_thinking"] is False for r in captured)


# --------------------------------------------------------------------------- #
# Config defaults
# --------------------------------------------------------------------------- #
def test_dashscope_defaults_to_qwen(clean_env):
    clean_env.setenv("EBS_LLM_BASE_URL", DASHSCOPE)
    cfg = Config.from_env()
    assert cfg.synth_model == "qwen3.7-flash"
    assert cfg.rerank_model == "qwen3.7-flash"


def test_deepseek_defaults_unchanged(clean_env):
    cfg = Config.from_env()
    assert cfg.llm_base_url == DEEPSEEK
    assert cfg.synth_model == "deepseek-v4-pro"
    assert cfg.rerank_model == "deepseek-v4-flash"


def test_explicit_models_win(clean_env):
    clean_env.setenv("EBS_LLM_BASE_URL", DASHSCOPE)
    clean_env.setenv("EBS_SYNTH_MODEL", "qwen-plus")
    clean_env.setenv("EBS_RERANK_MODEL", "qwen-turbo")
    cfg = Config.from_env()
    assert (cfg.synth_model, cfg.rerank_model) == ("qwen-plus", "qwen-turbo")


# --------------------------------------------------------------------------- #
# Synthesis fallback
# --------------------------------------------------------------------------- #
def test_fallback_model_per_provider(clean_env):
    assert llm.synth_fallback_model(Config(llm_base_url=DEEPSEEK)) == "deepseek-v4-pro"
    assert llm.synth_fallback_model(
        Config(llm_base_url=DASHSCOPE, rerank_model="qwen3.7-flash")) == "qwen3.7-flash"
    assert llm.synth_fallback_model(
        Config(llm_base_url=DASHSCOPE, synth_fallback_model="qwen-plus")) == "qwen-plus"
    clean_env.setenv("EBS_LLM_BASE_URL", DASHSCOPE)
    assert llm.synth_fallback_model(Config.from_env()) == "qwen3.7-flash"


def test_separate_synth_provider_falls_back_to_qwen_not_deepseek(monkeypatch):
    calls = []

    def _chat(system, user, **kw):
        calls.append(kw)
        if len(calls) == 1:
            raise RuntimeError("primary down")
        kw["usage"].update(model=kw["model"], input_tokens=1, output_tokens=1)
        return "{}"

    monkeypatch.setattr(llm, "chat", _chat)
    cfg = Config(llm_api_key="qk", llm_base_url=DASHSCOPE, rerank_model="qwen3.7-flash",
                 synth_model="gpt-oss-120b", synth_base_url="https://api.groq.com/openai/v1",
                 synth_api_key="gk")
    call = llm.synth_caller(cfg)
    call("s", "u")
    fb = calls[1]
    assert (fb["model"], fb["base_url"], fb["api_key"]) == ("qwen3.7-flash", DASHSCOPE, "qk")
    assert call.usage["model"] == "qwen3.7-flash"


def test_same_provider_failure_does_not_retry_with_deepseek(monkeypatch):
    calls = []

    def _chat(system, user, **kw):
        calls.append(kw["model"])
        raise RuntimeError("HTTP 401")

    monkeypatch.setattr(llm, "chat", _chat)
    cfg = Config(llm_api_key="qk", llm_base_url=DASHSCOPE, synth_model="qwen3.7-flash")
    with pytest.raises(RuntimeError):
        llm.synth_caller(cfg)("s", "u")
    assert calls == ["qwen3.7-flash"]


# --------------------------------------------------------------------------- #
# Report cost block + SDK default caller
# --------------------------------------------------------------------------- #
def test_report_cost_names_model_that_answered(captured):
    from ebsearch.render import render_markdown
    from ebsearch.synthesize.report import synthesize

    cfg = Config(llm_api_key="k", llm_base_url=DASHSCOPE, synth_model="qwen3.7-flash")
    report = synthesize(TOPIC, _summaries(), cfg, llm_call=llm.synth_caller(cfg))
    assert report.cost["model"] == "qwen3.7-flash"
    assert report.cost["input_tokens"] == 21 and report.cost["output_tokens"] == 4
    assert "input_tokens=21 · output_tokens=4" in render_markdown(report)


@pytest.mark.parametrize("base,expect", [
    (DASHSCOPE, {"extra_body": {"enable_thinking": False}}),
    (DEEPSEEK, {}),
])
def test_default_sdk_caller_extra_body(monkeypatch, base, expect):
    seen = {}

    class _OpenAI:
        def __init__(self, **kw):
            self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=self._c))

        def _c(self, **kw):
            seen.update(kw)
            msg = types.SimpleNamespace(content="{}")
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)])

    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(OpenAI=_OpenAI))
    from ebsearch.synthesize.report import _default_llm_call

    _default_llm_call(Config(llm_api_key="k", llm_base_url=base, synth_model="m"))("s", "u")
    assert {k: v for k, v in seen.items() if k == "extra_body"} == expect
