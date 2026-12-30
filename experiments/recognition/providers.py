"""Provider adapters for the recognition study (docs/recognition_design.md, Section 5).

One entry point: ask(client, spec, system, user, schema) -> Reply. Four APIs: anthropic, openai, google, deepseek.
Model strings, prices and efforts come from a models file (load_models); nothing here names a model as a default.

Transport errors and API errors that the SDK does not recover from raise ProviderDown. The caller must never turn a
ProviderDown into a choice. SDK imports are lazy, so the module loads without any SDK installed.
"""
from __future__ import annotations

import json
import math
import os
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Optional

APIS = ("anthropic", "openai", "google", "deepseek", "openrouter")
MAX_TOKENS = 8000
SDK_RETRIES = 6            # SDK-level retries for connection errors, 429 and 5xx; then ProviderDown
PLACEHOLDER_KEY = "injected-by-proxy"   # the proxy of the environment replaces this value
DEEPSEEK_URL = "https://api.deepseek.com"
OPENROUTER_URL = "https://openrouter.ai/api/v1"
TIMEOUT_S = 600.0
GOOGLE_RETRY_TRIES = SDK_RETRIES + 1
BACKOFF_BASE_S = 1.0       # our own retries for google transport errors; tests set this to 0
BACKOFF_CAP_S = 30.0
BLOCK_CODES_OPENAI = {"invalid_prompt", "content_policy_violation", "content_filter"}
BLOCK_TEXT_DEEPSEEK = "Content Exists Risk"
REFUSAL_GOOGLE = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "IMAGE_SAFETY", "IMAGE_PROHIBITED_CONTENT", "MODEL_ARMOR"}
ANTHROPIC_STATUS = {"end_turn": "ok", "stop_sequence": "ok", "refusal": "refusal", "max_tokens": "truncated"}
DEEPSEEK_STATUS = {"stop": "ok", "length": "truncated", "content_filter": "refusal"}
TRANSPORT_HINTS = ("APIConnectionError", "APITimeoutError", "Connect", "Timeout", "TransportError")


class ProviderDown(Exception):
    """An API could not answer after the SDK's own retries, or refused the request outright (400, 401, 403, 404)."""

    def __init__(self, api: str, reason: str):
        super().__init__(f"provider {api} down: {reason}")
        self.api = api
        self.reason = reason


@dataclass(frozen=True)
class Reply:
    text: Optional[str]
    status: str              # ok, refusal, truncated, other
    model: str               # model string returned by the service
    input_tokens: int
    output_tokens: int       # includes thinking, as billed
    thinking_tokens: int
    usage_missing: bool = False   # the service sent no usage; the tokens are a worst-case estimate
    blocked: bool = False         # the service's content filter refused the request (a 400, see ask)
    service_provider: Optional[str] = None   # openrouter: the upstream provider that answered
    service_cost: Optional[float] = None     # openrouter: the cost the service reported, USD


@dataclass(frozen=True)
class ModelSpec:
    name: str                # short alias, M1 ...
    api: str
    model: str
    price_in: float          # USD per million input tokens
    price_out: float         # USD per million output tokens, thinking included
    developer: str           # free text: who made the model (used for coder independence)
    effort: Optional[str] = None
    key_env: Optional[str] = None
    upstream: Optional[str] = None   # openrouter only: the upstream provider to pin, if any


def norm_model(spec: ModelSpec) -> str:
    """Model string for comparisons: openrouter strings are "vendor/model"; the vendor prefix is dropped."""
    m = spec.model
    if spec.api == "openrouter" and "/" in m:
        m = m.split("/", 1)[1]
    return m.strip().lower()


def norm_developer(spec: ModelSpec) -> str:
    return spec.developer.strip().lower()


def _num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def load_models(path) -> dict:
    """Read a models file (a JSON list). Reject placeholders, duplicate names, unknown APIs and non-positive prices."""
    data = json.loads(Path(path).read_text())
    if not isinstance(data, list) or not data:
        raise ValueError(f"{path}: expected a non-empty JSON list of models")
    out: dict = {}
    for k, row in enumerate(data):
        where = f"{path} entry {k}"
        if not isinstance(row, dict):
            raise ValueError(f"{where}: not an object")
        for key, val in row.items():
            if isinstance(val, str) and "FILL" in val:
                raise ValueError(f"{where}: placeholder {key}={val!r} must be filled in")
        for key in ("name", "api", "model", "price_in", "price_out", "developer"):
            if key not in row:
                raise ValueError(f"{where}: missing {key}")
        if not isinstance(row["developer"], str) or not row["developer"].strip():
            raise ValueError(f"{where}: developer must be a non-empty string")
        if row.get("upstream") is not None and (not isinstance(row["upstream"], str) or not row["upstream"]):
            raise ValueError(f"{where}: upstream must be a non-empty string when given")
        name = row["name"]
        if not isinstance(name, str) or not name:
            raise ValueError(f"{where}: name must be a non-empty string")
        if name in out:
            raise ValueError(f"{where}: duplicate name {name}")
        if row["api"] not in APIS:
            raise ValueError(f"{where}: unknown api {row['api']!r}; expected one of {APIS}")
        if not isinstance(row["model"], str) or not row["model"]:
            raise ValueError(f"{where}: model must be a non-empty string")
        for key in ("price_in", "price_out"):
            if not _num(row[key]) or row[key] <= 0:
                raise ValueError(f"{where}: {key} must be a positive number")
        out[name] = ModelSpec(name, row["api"], row["model"], float(row["price_in"]), float(row["price_out"]),
                              row["developer"].strip(), row.get("effort"), row.get("key_env"), row.get("upstream"))
    return out


def api_key(spec: ModelSpec) -> str:
    """The key from the variable named by key_env when it is set; otherwise the proxy placeholder. Never printed."""
    if spec.key_env:
        val = os.environ.get(spec.key_env)
        if val:
            return val
    return PLACEHOLDER_KEY


def make_client(spec: ModelSpec):
    """Build the official SDK client for spec.api (imports here, so tests never need the SDKs)."""
    key = api_key(spec)
    if spec.api == "anthropic":
        import anthropic
        return anthropic.Anthropic(api_key=key, max_retries=SDK_RETRIES, timeout=TIMEOUT_S)
    if spec.api == "openai":
        import openai
        return openai.OpenAI(api_key=key, max_retries=SDK_RETRIES, timeout=TIMEOUT_S)
    if spec.api == "deepseek":
        import openai
        return openai.OpenAI(api_key=key, base_url=DEEPSEEK_URL, max_retries=SDK_RETRIES, timeout=TIMEOUT_S)
    if spec.api == "openrouter":
        import openai
        return openai.OpenAI(api_key=key, base_url=OPENROUTER_URL, max_retries=SDK_RETRIES, timeout=TIMEOUT_S)
    if spec.api == "google":
        from google import genai
        return genai.Client(api_key=key, http_options=google_http_options())
    raise ValueError(f"unknown api {spec.api}")


def json_keys_line(schema: dict) -> str:
    """One neutral line naming the JSON keys, for APIs that do not enforce the schema (deepseek)."""
    parts = [f'"{k}" ({_describe(v)})' for k, v in schema["properties"].items()]
    return "Reply with one JSON object with the keys " + ", ".join(parts) + "."


def _describe(v: dict) -> str:
    if "enum" in v:
        return "one of " + ", ".join(str(x) for x in v["enum"])
    if v.get("type") == "array":
        return "a list whose items are " + _describe(v["items"])
    return {"string": "a string", "integer": "an integer"}.get(v.get("type"), str(v.get("type")))


def _opt(x) -> Optional[int]:
    return None if x is None else int(x)


def _status_of(exc) -> Optional[int]:
    for attr in ("status_code", "code"):
        val = getattr(exc, attr, None)
        if isinstance(val, int) and not isinstance(val, bool):
            return val
    return None


def _httpx_modules() -> list:
    """httpx2 and httpx, whichever are importable. The google SDK raises httpx2 errors."""
    mods = []
    for name in ("httpx2", "httpx"):
        try:
            mods.append(__import__(name))
        except ImportError:
            pass
    return mods


def _transport_classes() -> tuple:
    """Builtin connection and timeout errors, and every TransportError of httpx2 or httpx (with all subclasses)."""
    classes = [ConnectionError, TimeoutError]
    for mod in _httpx_modules():
        classes.append(mod.TransportError)
    return tuple(classes)


def _is_transport(exc) -> bool:
    if isinstance(exc, _transport_classes()):
        return True
    return any(h in type(exc).__name__ for h in TRANSPORT_HINTS)


def _retried_by_sdk(exc) -> bool:
    """The google SDK retries only httpx(2) timeouts and connect errors itself (plus retriable API statuses)."""
    for mod in _httpx_modules():
        if isinstance(exc, (mod.TimeoutException, mod.ConnectError)):
            return True
    return False


def _is_blocked(spec: ModelSpec, exc) -> bool:
    """A 400 that is clearly the service's content filter, and nothing else."""
    if _status_of(exc) != 400:
        return False
    if spec.api == "openai":
        return getattr(exc, "code", None) in BLOCK_CODES_OPENAI
    if spec.api == "deepseek":
        return BLOCK_TEXT_DEEPSEEK in str(exc)
    return False


def _backoff(k: int) -> float:
    return min(BACKOFF_CAP_S, BACKOFF_BASE_S * (2 ** k))


def _finish(spec: ModelSpec, raw: Reply, system: str, user: str) -> Reply:
    """A worst-case token estimate when the service sent no usage, flagged; the attempt is never counted as 0."""
    if raw.input_tokens is not None and raw.output_tokens is not None:
        return replace(raw, model=raw.model or spec.model)
    return replace(raw, model=raw.model or spec.model, input_tokens=math.ceil((len(system) + len(user)) / 3.0),
                   output_tokens=MAX_TOKENS, thinking_tokens=0, usage_missing=True)


def ask(client, spec: ModelSpec, system: str, user: str, schema: dict) -> Reply:
    """One paid call. Returns a Reply. Raises ProviderDown for transport failures and for other 4xx answers.

    Retries happen in two places only and never nest. The SDK retries timeouts, connect errors and retriable
    statuses itself. Our loop (google only) retries a transport error the SDK does not retry (ReadError,
    WriteError, RemoteProtocolError, ...). It never retries an error that carries an HTTP status, and never one
    the SDK already retried. A content-filter 400 becomes a blocked refusal (see _is_blocked).
    """
    call = {"anthropic": _ask_anthropic, "openai": _ask_openai, "google": _ask_google,
            "deepseek": _ask_deepseek, "openrouter": _ask_openrouter}[spec.api]
    tries = GOOGLE_RETRY_TRIES if spec.api == "google" else 1
    for k in range(tries):
        try:
            return _finish(spec, call(client, spec, system, user, schema), system, user)
        except Exception as exc:  # decide only on the error kind; anything else is a bug and propagates
            if _is_blocked(spec, exc):
                return Reply(None, "refusal", spec.model, 0, 0, 0, blocked=True)
            if _status_of(exc) is None and not _is_transport(exc):
                raise
            own_retry = (spec.api == "google" and _status_of(exc) is None
                         and _is_transport(exc) and not _retried_by_sdk(exc))
            if own_retry and k + 1 < tries:
                time.sleep(_backoff(k))
                continue
            why = type(exc).__name__ + (f" status {_status_of(exc)}" if _status_of(exc) is not None else "")
            raise ProviderDown(spec.api, why) from exc
    raise AssertionError("unreachable")


def google_http_options():
    """HTTP options for the google client. The SDK's timeout is in milliseconds."""
    from google.genai import types
    retry = types.HttpRetryOptions(attempts=GOOGLE_RETRY_TRIES)   # the SDK retries timeouts and connect errors only
    return types.HttpOptions(timeout=int(TIMEOUT_S * 1000), retry_options=retry)


def _ask_anthropic(client, spec, system, user, schema):
    oc = {"format": {"type": "json_schema", "schema": schema}}
    if spec.effort:
        oc["effort"] = spec.effort
    resp = client.messages.create(model=spec.model, max_tokens=MAX_TOKENS, system=system,
                                  messages=[{"role": "user", "content": user}], output_config=oc)
    texts = [b.text for b in resp.content if getattr(b, "type", None) == "text"]
    u = getattr(resp, "usage", None)
    det = getattr(u, "output_tokens_details", None)
    think = int(getattr(det, "thinking_tokens", 0) or 0) if det is not None else 0
    return Reply("".join(texts) if texts else None, ANTHROPIC_STATUS.get(resp.stop_reason, "other"), resp.model,
                 _opt(getattr(u, "input_tokens", None)), _opt(getattr(u, "output_tokens", None)), think)


def _ask_openai(client, spec, system, user, schema):
    fmt = {"type": "json_schema", "name": "answer", "schema": schema, "strict": True}
    kw = dict(model=spec.model, instructions=system, input=user, max_output_tokens=MAX_TOKENS, store=False,
              text={"format": fmt})
    if spec.effort:
        kw["reasoning"] = {"effort": spec.effort}
    resp = client.responses.create(**kw)
    refused = any(getattr(item, "type", None) == "message"
                  and any(getattr(c, "type", None) == "refusal" for c in item.content) for item in resp.output)
    if refused:
        status = "refusal"
    elif resp.status == "completed":
        status = "ok"
    elif resp.status == "incomplete":
        reason = resp.incomplete_details.reason if resp.incomplete_details is not None else None
        status = {"content_filter": "refusal", "max_output_tokens": "truncated"}.get(reason, "other")
    else:
        status = "other"
    u = getattr(resp, "usage", None)
    det = getattr(u, "output_tokens_details", None)
    think = int(getattr(det, "reasoning_tokens", 0) or 0) if det is not None else 0
    return Reply(resp.output_text, status, resp.model, _opt(getattr(u, "input_tokens", None)),
                 _opt(getattr(u, "output_tokens", None)), think)


def _enum_name(x) -> str:
    return x.name if hasattr(x, "name") else str(x)


def _ask_google(client, spec, system, user, schema):
    cfg = {"system_instruction": system, "response_mime_type": "application/json", "response_json_schema": schema,
           "max_output_tokens": MAX_TOKENS}
    if spec.effort:
        cfg["thinking_config"] = {"thinking_level": spec.effort.upper()}
    resp = client.models.generate_content(model=spec.model, contents=user, config=cfg)
    cand = resp.candidates[0] if resp.candidates else None
    fb = resp.prompt_feedback
    if fb is not None and fb.block_reason:
        status = "refusal"
    elif cand is None:
        status = "other"
    else:
        fr = _enum_name(cand.finish_reason) if cand.finish_reason is not None else "OTHER"
        if fr == "STOP":
            status = "ok"
        elif fr == "MAX_TOKENS":
            status = "truncated"
        elif fr in REFUSAL_GOOGLE:
            status = "refusal"
        else:
            status = "other"
    um = resp.usage_metadata
    text = resp.text if cand is not None else None
    if um is None:
        think, inp, out = 0, None, None          # no usage at all: flagged by _finish
    else:
        # An absent count inside usage_metadata means 0. The billed output is candidates plus thoughts.
        think = int(um.thoughts_token_count or 0)
        inp = _opt(um.prompt_token_count)
        out = int(um.candidates_token_count or 0) + think
    return Reply(text, status, resp.model_version or spec.model, inp, out, think)


def _ask_deepseek(client, spec, system, user, schema):
    kw = dict(model=spec.model,
              messages=[{"role": "system", "content": system + "\n\n" + json_keys_line(schema)},
                        {"role": "user", "content": user}],
              response_format={"type": "json_object"}, max_tokens=MAX_TOKENS)
    if spec.effort:
        kw["reasoning_effort"] = spec.effort
    resp = client.chat.completions.create(**kw)
    ch = resp.choices[0]
    u = getattr(resp, "usage", None)
    det = getattr(u, "completion_tokens_details", None)
    think = int(getattr(det, "reasoning_tokens", 0) or 0) if det is not None else 0
    return Reply(ch.message.content, DEEPSEEK_STATUS.get(ch.finish_reason, "other"), resp.model,
                 _opt(getattr(u, "prompt_tokens", None)), _opt(getattr(u, "completion_tokens", None)), think)


def _error_of(obj):
    """An error object inside an HTTP 200 body, as OpenRouter sends it (top level or on the choice)."""
    err = getattr(obj, "error", None)
    if err is None and getattr(obj, "model_extra", None):
        err = obj.model_extra.get("error")
    return err


def _extra(obj, name):
    val = getattr(obj, name, None)
    if val is None and getattr(obj, "model_extra", None):
        val = obj.model_extra.get(name)
    return val


def _ask_openrouter(client, spec, system, user, schema):
    provider = {"require_parameters": True, "allow_fallbacks": False}
    if spec.upstream:
        provider["only"] = [spec.upstream]
    extra = {"provider": provider, "usage": {"include": True}}
    if spec.effort:
        extra["reasoning"] = {"effort": spec.effort}
    kw = dict(model=spec.model,
              messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
              response_format={"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": schema}},
              max_tokens=MAX_TOKENS, extra_body=extra)
    resp = client.chat.completions.create(**kw)
    if _error_of(resp):
        raise ProviderDown("openrouter", f"error object in a 200 reply: {str(_error_of(resp))[:200]}")
    if not resp.choices:
        raise ProviderDown("openrouter", "reply without choices")
    ch = resp.choices[0]
    if _error_of(ch):
        raise ProviderDown("openrouter", f"error object on the choice: {str(_error_of(ch))[:200]}")
    msg = ch.message
    if getattr(msg, "refusal", None) or ch.finish_reason == "content_filter":
        status = "refusal"
    elif ch.finish_reason == "length":
        status = "truncated"
    elif ch.finish_reason == "stop":
        status = "ok"
    else:
        status = "other"
    u = getattr(resp, "usage", None)
    det = getattr(u, "completion_tokens_details", None)
    think = int(getattr(det, "reasoning_tokens", 0) or 0) if det is not None else 0
    cost = _extra(u, "cost")
    return Reply(msg.content, status, resp.model, _opt(getattr(u, "prompt_tokens", None)),
                 _opt(getattr(u, "completion_tokens", None)), think,
                 service_provider=_extra(resp, "provider"),
                 service_cost=None if cost is None else float(cost))
