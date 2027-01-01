"""Which model the assistant talks to: Amazon Bedrock (the default), Claude through Anthropic's own API, or Gemini through
Google's. One function, `converse`, takes and returns the Converse shape the assistant already uses, so the tools, charts and
optimiser behave the same whichever model answers.

Settings (the assistant is off until the chosen provider is complete):
  LLM_PROVIDER          bedrock (default), anthropic, gemini, or demo (a scripted stand-in: no model, no key, nothing sent anywhere)
  ANTHROPIC_API_KEY     } for LLM_PROVIDER=anthropic
  ANTHROPIC_MODEL       }
  GEMINI_API_KEY        } for LLM_PROVIDER=gemini
  GEMINI_MODEL          }
  LLM_MAX_TOKENS        longest reply (falls back to BEDROCK_MAX_TOKENS, then 1200)
  LLM_TIMEOUT_SECONDS   default 60
  LLM_TEMPERATURE       optional; unset leaves the provider's default (Bedrock keeps its own 0.2)
Bedrock's own settings are in `bedrock.py`.

Keys are read from the environment on each call and are never stored, logged or put in an error message. Nothing here keeps
what was asked or answered. A direct provider has no Bedrock Guardrails: see docs/LLM_PROVIDERS.md before using one with real data.
"""
import json
import os
import re
import urllib.error
import urllib.request

DEFAULT_MAX_TOKENS = 1200
PROVIDERS = {"bedrock": "Amazon Bedrock", "anthropic": "Anthropic API (Claude)", "gemini": "Google Gemini API", "demo": "Demo mode"}
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
_MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")


class LLMError(Exception):
    """Something went wrong talking to the model; the message is safe to show to a person."""


def _env(name, default=""):
    return (os.environ.get(name) or default).strip()


def provider():
    return _env("LLM_PROVIDER", "bedrock").lower()


def _number(name, default, low, high, cast=int):
    try:
        return max(low, min(high, cast(_env(name))))
    except ValueError:
        return default


def settings():
    """Everything except the keys, which are read only when a call is made."""
    max_tokens = _number("LLM_MAX_TOKENS", None, 100, 8000) or _number("BEDROCK_MAX_TOKENS", DEFAULT_MAX_TOKENS, 100, 8000)
    temperature = _number("LLM_TEMPERATURE", None, 0.0, 2.0, float) if _env("LLM_TEMPERATURE") else None
    return {"provider": provider(), "max_tokens": max_tokens, "temperature": temperature,
            "timeout": _number("LLM_TIMEOUT_SECONDS", 60, 5, 300),
            "model": {"anthropic": _env("ANTHROPIC_MODEL"), "gemini": _env("GEMINI_MODEL")}}


def enabled():
    """The assistant is on only when the chosen provider has everything it needs."""
    p = provider()
    if p == "bedrock":
        from . import bedrock
        return bedrock.enabled()
    if p == "anthropic":
        return bool(_env("ANTHROPIC_API_KEY") and _env("ANTHROPIC_MODEL"))
    if p == "gemini":
        return bool(_env("GEMINI_API_KEY") and _env("GEMINI_MODEL"))
    return p == "demo"


def label():
    """Where questions and figures go, in words a person can read on the page. Never includes a key."""
    p = provider()
    if p == "bedrock":
        from . import bedrock
        return f"Amazon Bedrock ({bedrock.settings()['region']})"
    if p == "demo":
        return "nowhere. Demo mode gives scripted answers, and the figures come from the app's own calculations"
    if p in ("anthropic", "gemini"):
        return f"{PROVIDERS[p]}, model {settings()['model'][p] or 'not set'}"
    return "an unknown provider (check LLM_PROVIDER)"


def not_ready_message():
    """What to tell the administrator when the assistant is off."""
    p = provider()
    if p == "bedrock":
        return "connect it to Amazon Bedrock (see docs/BEDROCK_SETUP.md)"
    if p in ("anthropic", "gemini"):
        k, m = ("ANTHROPIC_API_KEY", "ANTHROPIC_MODEL") if p == "anthropic" else ("GEMINI_API_KEY", "GEMINI_MODEL")
        return f"set {k} and {m} in .env (see docs/LLM_PROVIDERS.md)"
    return "set LLM_PROVIDER to bedrock, anthropic, gemini or demo (see docs/LLM_PROVIDERS.md)"


# ---------------------------------------------------------------- the network call (replaceable in tests)
def _urllib_post(url, headers, body, timeout):
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers={"content-type": "application/json", **headers}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:                  # the body can echo account details: only the status is kept
        return exc.code, {}


_post = _urllib_post


def set_transport(fake):
    """Tests give a stand-in with the same signature as _urllib_post; None goes back to the real network."""
    global _post
    _post = fake or _urllib_post


def _friendly(status, name):
    if status in (401, 403):
        return f"The assistant's {name} key was not accepted. Ask the administrator to check it."
    if status == 404:
        return f"The assistant's {name} model was not found. Ask the administrator to check the model name."
    if status == 400 or status == 422:
        return f"{name} did not accept the request. Ask the administrator to check the model name and settings."
    if status == 429:
        return "The assistant is busy. Please try again in a minute."
    return "The assistant could not answer just now. Please try again."


def converse(messages, system, tools):
    """One call to the model. Takes and returns the Converse shape. Raises LLMError with a safe message."""
    p = provider()
    if p == "bedrock":
        from . import bedrock
        return bedrock.converse(messages, system, tools)
    if p == "demo":
        from . import demo_llm
        return demo_llm.converse(messages, system, tools)
    if p not in PROVIDERS:
        raise LLMError("LLM_PROVIDER must be bedrock, anthropic, gemini or demo.")
    if not enabled():
        raise LLMError("The assistant is not switched on.")
    from . import llm_direct
    s = settings()
    model = s["model"][p]
    if not _MODEL_NAME.match(model):
        raise LLMError(f"The {PROVIDERS[p]} model name is not valid. Ask the administrator to check it.")
    if p == "anthropic":
        url, headers = ANTHROPIC_URL, {"x-api-key": _env("ANTHROPIC_API_KEY"), "anthropic-version": ANTHROPIC_VERSION}
        body = llm_direct.anthropic_request(model, messages, system, tools, s["max_tokens"], s["temperature"])
    else:
        url, headers = GEMINI_URL.format(model=model), {"x-goog-api-key": _env("GEMINI_API_KEY")}
        body = llm_direct.gemini_request(messages, system, tools, s["max_tokens"], s["temperature"])
    try:
        status, payload = _post(url, headers, body, s["timeout"])
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):       # network trouble or unreadable reply: say what to do, never why
        raise LLMError(f"The assistant could not reach {PROVIDERS[p]}. Ask IT to check the server's internet access.") from None
    if status != 200 or not isinstance(payload, dict):
        raise LLMError(_friendly(status, PROVIDERS[p]))
    try:
        return llm_direct.anthropic_response(payload) if p == "anthropic" else llm_direct.gemini_response(payload, tools)
    except (KeyError, TypeError, AttributeError):
        raise LLMError("The assistant got a reply it could not read. Please try again.") from None
