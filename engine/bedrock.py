"""Amazon Bedrock access for the assistant: settings from the environment, one Converse call, safe errors.

The app runs on the company's own server; only the assistant's model calls go to Bedrock. Nothing here stores or logs
what was asked or answered, and credentials are never printed (the AWS SDK finds them: an IAM role, environment
variables, a profile, or IAM Roles Anywhere on an on-premise server).

Settings (all optional until the assistant is switched on; BEDROCK_MODEL_ID switches it on):
  BEDROCK_REGION             default ap-south-1 (Mumbai); ap-south-2 is Hyderabad
  BEDROCK_MODEL_ID           a model id or an inference profile id, for example the India profile of a Claude model
  BEDROCK_GUARDRAIL_ID       the guardrail to attach to every call (recommended)
  BEDROCK_GUARDRAIL_VERSION  its version, "DRAFT" while testing
  BEDROCK_MAX_TOKENS         longest reply, default 1200
"""
import os

from .llm import LLMError

DEFAULT_REGION = "ap-south-1"
DEFAULT_MAX_TOKENS = 1200


class BedrockError(LLMError):
    """Something went wrong talking to Bedrock; the message is safe to show to a person."""


def _env(name, default=""):
    return (os.environ.get(name) or default).strip()


def settings():
    try:
        max_tokens = max(100, min(4000, int(_env("BEDROCK_MAX_TOKENS", str(DEFAULT_MAX_TOKENS)))))
    except ValueError:
        max_tokens = DEFAULT_MAX_TOKENS
    return {
        "region": _env("BEDROCK_REGION", DEFAULT_REGION),
        "model_id": _env("BEDROCK_MODEL_ID"),
        "guardrail_id": _env("BEDROCK_GUARDRAIL_ID"),
        "guardrail_version": _env("BEDROCK_GUARDRAIL_VERSION", "DRAFT"),
        "max_tokens": max_tokens,
    }


def enabled():
    """The assistant is off until a model is named."""
    return bool(settings()["model_id"])


_client = None


def client():
    """The Bedrock runtime client, made on first use. boto3 is only needed when the assistant is on."""
    global _client
    if _client is None:
        try:
            import boto3
            from botocore.config import Config
        except ImportError:
            raise BedrockError("The assistant needs the AWS library. Run: pip install boto3") from None
        s = settings()
        _client = boto3.client("bedrock-runtime", region_name=s["region"],
                               config=Config(retries={"max_attempts": 3, "mode": "standard"},
                                             connect_timeout=10, read_timeout=60))
    return _client


def set_client(fake):
    """Tests give a stand-in; None goes back to the real client."""
    global _client
    _client = fake


def _friendly(exc):
    """A message that says what to do, without the AWS text (it can carry account and key details)."""
    code = ""
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        code = (response.get("Error") or {}).get("Code", "")
    name = type(exc).__name__
    if code in ("AccessDeniedException", "UnrecognizedClientException", "ExpiredTokenException") or "Credentials" in name:
        return "The assistant is not allowed to use AWS right now. Ask the administrator to check its AWS access."
    if code in ("ThrottlingException", "ServiceQuotaExceededException", "TooManyRequestsException"):
        return "The assistant is busy. Please try again in a minute."
    if code in ("ModelNotReadyException", "ModelTimeoutException", "ServiceUnavailableException", "InternalServerException"):
        return "The assistant could not answer just now. Please try again."
    if code == "ResourceNotFoundException" or code == "ValidationException":
        return "The assistant is not set up correctly (model or guardrail). Ask the administrator to check its settings."
    if "Endpoint" in name or "Connect" in name or "Timeout" in name:
        return "The assistant could not reach AWS. Ask IT to check the server's access to Bedrock."
    return "The assistant could not answer just now."


def converse(messages, system, tools):
    """One call to the model. Returns the Converse response dict. Raises BedrockError with a safe message."""
    s = settings()
    if not s["model_id"]:
        raise BedrockError("The assistant is not switched on.")
    kwargs = {
        "modelId": s["model_id"],
        "messages": messages,
        "system": [{"text": system}],
        "inferenceConfig": {"maxTokens": s["max_tokens"], "temperature": 0.2},
    }
    if tools:
        kwargs["toolConfig"] = {"tools": [{"toolSpec": t} for t in tools]}
    if s["guardrail_id"]:
        kwargs["guardrailConfig"] = {"guardrailIdentifier": s["guardrail_id"], "guardrailVersion": s["guardrail_version"]}
    try:
        return client().converse(**kwargs)
    except BedrockError:
        raise
    except Exception as exc:               # botocore errors, network errors: say what to do, never echo the details
        raise BedrockError(_friendly(exc)) from None
