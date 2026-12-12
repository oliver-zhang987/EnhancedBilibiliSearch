"""Tiny OpenAI-compatible chat client (stdlib only, no `openai`/`httpx`).

Used for the three LLM touch-points, all OpenAI-compatible (DeepSeek, or Aliyun
DashScope/Qwen — which always gets ``enable_thinking: false``):
  * synthesis  — the one strong call (cfg.synth_model, e.g. deepseek-v4-pro)
  * rerank     — optional cheap call (cfg.rerank_model, e.g. deepseek-v4-flash)
  * expansion  — optional cheap call (cfg.rerank_model)

Note (validated): deepseek-v4-* are *reasoning* models — with a small max_tokens they
spend the budget "thinking" and return empty content. So we default to a generous
max_tokens and the rerank/expand adapters add a "give the conclusion, don't over-reason"
system nudge.
"""
from __future__ import annotations

import json
import urllib.request
from concurrent.futures import CancelledError
from threading import Event
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlparse

QWEN_DEFAULT_MODEL = "qwen3.7-flash"


def _host(base_url: Optional[str]) -> str:
    return (urlparse(base_url or "").hostname or "").lower()


def is_dashscope(base_url: Optional[str]) -> bool:
    """True for Aliyun DashScope endpoints (dashscope[-intl|-us].aliyuncs.com)."""
    h = _host(base_url)
    return h.startswith("dashscope") and h.endswith(".aliyuncs.com")


def is_deepseek(base_url: Optional[str]) -> bool:
    return _host(base_url) == "api.deepseek.com"


def provider_extra_body(base_url: Optional[str]) -> Optional[Dict[str, Any]]:
    """Provider-specific JSON body fields. DashScope's hybrid-thinking Qwen models
    take a non-standard ``enable_thinking``; we always disable it (see
    https://help.aliyun.com/zh/model-studio/deep-thinking). Other providers get
    nothing — a Qwen-only field could be rejected there."""
    if is_dashscope(base_url):
        return {"enable_thinking": False}
    return None


def default_model(base_url: Optional[str], fallback: str) -> str:
    """Default model when none is configured, so an unset model var never pairs a
    DeepSeek model name with DashScope credentials."""
    return QWEN_DEFAULT_MODEL if is_dashscope(base_url) else fallback


def chat(
    system: str,
    user: str,
    *,
    model: str,
    base_url: str,
    api_key: str,
    max_tokens: int = 4096,
    temperature: float = 0.3,
    timeout: float = 180.0,
    proxy: Optional[str] = None,
    usage: Optional[Dict[str, Any]] = None,
) -> str:
    """One blocking chat completion. Returns the assistant text ("" on empty).

    `proxy` (e.g. "http://host:port") routes this request through a forward proxy
    via CONNECT — TLS stays end-to-end to the provider, so the proxy never sees the
    key. Used to reach geo-blocked providers (Groq/OpenAI) from the China server.

    `usage`, if given, is filled with the response's model and token counts.
    """
    url = (base_url or "https://api.deepseek.com").rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "messages": (
            ([{"role": "system", "content": system}] if system else [])
            + [{"role": "user", "content": user}]
        ),
    }
    payload.update(provider_extra_body(url) or {})
    body = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": "Bearer %s" % (api_key or ""),
    }
    if proxy:
        # Explicit CONNECT tunnel. urllib's ProxyHandler does NOT reliably tunnel
        # HTTPS — it leaks the request to the origin IP (-> geo-block 403). This
        # mirrors `curl -x`: plain connect to the proxy, CONNECT to the target,
        # then TLS end-to-end to the target (the proxy never sees the key/body).
        import http.client
        import ssl as _ssl
        from urllib.parse import urlparse
        pu, tu = urlparse(proxy), urlparse(url)
        conn = http.client.HTTPSConnection(
            pu.hostname, pu.port or 8080, timeout=timeout,
            context=_ssl.create_default_context())
        conn.set_tunnel(tu.hostname, tu.port or 443)
        try:
            conn.request("POST", tu.path + (("?" + tu.query) if tu.query else ""),
                         body=body, headers=headers)
            r = conn.getresponse()
            raw = r.read().decode("utf-8")
            if r.status >= 400:
                raise RuntimeError("HTTP %s via proxy: %s" % (r.status, raw[:200]))
        finally:
            conn.close()
        data = json.loads(raw)
    else:
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    if usage is not None:
        u = data.get("usage") or {}
        usage.update(model=model,
                     input_tokens=int(u.get("prompt_tokens") or 0),
                     output_tokens=int(u.get("completion_tokens") or 0))
    return (data["choices"][0]["message"].get("content") or "")


def synth_caller(cfg, *, cancel_event: Optional[Event] = None) -> Callable[[str, str], str]:
    """(system, user) -> text using the strong synthesis model.

    Uses synth_* credentials/proxy when set (e.g. Groq gpt-oss-120b via the overseas
    relay), else falls back to the shared llm_* provider direct.

    The returned callable exposes ``.usage`` — model + tokens of its last call —
    so the report's cost block names the model that actually answered.
    """
    base = getattr(cfg, "synth_base_url", None) or cfg.llm_base_url
    key = getattr(cfg, "synth_api_key", None) or cfg.llm_api_key or ""
    proxy = getattr(cfg, "synth_proxy", None)
    model = getattr(cfg, "synth_model", "deepseek-v4-pro")

    def _c(system: str, user: str) -> str:
        if cancel_event is not None and cancel_event.is_set():
            raise CancelledError
        _c.usage = {}
        try:
            return chat(system, user, model=model, base_url=base, api_key=key,
                        max_tokens=8000, temperature=0.3, proxy=proxy, usage=_c.usage)
        except Exception:
            # A failed in-flight call after cancellation leaves a partial report,
            # regardless of whether a separate fallback provider is configured.
            if cancel_event is not None and cancel_event.is_set():
                raise CancelledError
            if not proxy and base == cfg.llm_base_url:
                raise  # we're already on the fallback target; don't loop
            return chat(system, user, model=synth_fallback_model(cfg),
                        base_url=cfg.llm_base_url, api_key=cfg.llm_api_key or "",
                        max_tokens=8192, temperature=0.3, usage=_c.usage)
    _c.usage = {}
    return _c


def synth_fallback_model(cfg) -> str:
    """Model for the synthesis fallback on the shared llm_* provider. It must be a
    model that provider serves: EBS_SYNTH_FALLBACK_MODEL if set, the historical
    deepseek-v4-pro on DeepSeek, else rerank_model (always paired with llm_*)."""
    explicit = getattr(cfg, "synth_fallback_model", None)
    if explicit:
        return explicit
    if is_deepseek(cfg.llm_base_url):
        return "deepseek-v4-pro"
    return getattr(cfg, "rerank_model", None) or default_model(cfg.llm_base_url, "deepseek-v4-pro")


_RERANK_NUDGE = "先直接给出结论（JSON），不要展开长篇推理。"


def planning_chat(cfg, system: str, user: str, usage: Dict[str, Any]) -> str:
    """Share the short JSON response budget between research and live comparisons."""
    return chat(f"{system}\n{_RERANK_NUDGE}", user, model=cfg.rerank_model,
                api_key=cfg.llm_api_key, base_url=cfg.llm_base_url, max_tokens=1024, usage=usage)


def rerank_caller(cfg, *, cancel_event: Optional[Event] = None) -> Optional[Callable[[str], str]]:
    """(prompt) -> text using the cheap model. None if no key configured.

    Matches rank.select's single-arg llm_call contract; folds the reasoning-model
    nudge into the system prompt and uses a generous token budget.
    """
    if not cfg.llm_api_key:
        return None

    def _c(prompt: str) -> str:
        if cancel_event is not None and cancel_event.is_set():
            return ""
        return chat(_RERANK_NUDGE, prompt, model=getattr(cfg, "rerank_model", "deepseek-v4-flash"),
                    base_url=cfg.llm_base_url, api_key=cfg.llm_api_key,
                    max_tokens=4096, temperature=0.2)
    return _c


def expand_caller(cfg, *, cancel_event: Optional[Event] = None) -> Optional[Callable[[str, str], str]]:
    """(system, user) -> text using the cheap model, for query expansion."""
    if not cfg.llm_api_key:
        return None

    def _c(system: str, user: str) -> str:
        if cancel_event is not None and cancel_event.is_set():
            return ""
        return chat(system, user, model=getattr(cfg, "rerank_model", "deepseek-v4-flash"),
                    base_url=cfg.llm_base_url, api_key=cfg.llm_api_key,
                    max_tokens=2048, temperature=0.4)
    return _c
