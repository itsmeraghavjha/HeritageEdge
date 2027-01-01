"""The provider layer: Bedrock stays the default, Claude and Gemini can be used directly. A stand-in replaces the network, so no
keys or accounts are needed (and nothing here proves the live services accept the requests: see docs/LLM_PROVIDERS.md)."""
import json
import urllib.error

import pytest

from engine import assistant, llm, llm_direct

SECRET = "sk-test-SECRET-do-not-leak-123"
ENV = ("LLM_PROVIDER", "ANTHROPIC_API_KEY", "ANTHROPIC_MODEL", "GEMINI_API_KEY", "GEMINI_MODEL", "LLM_MAX_TOKENS",
       "LLM_TEMPERATURE", "LLM_TIMEOUT_SECONDS", "BEDROCK_MODEL_ID", "BEDROCK_MAX_TOKENS")


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)
    yield
    llm.set_transport(None)


def use(monkeypatch, provider):
    monkeypatch.setenv("LLM_PROVIDER", provider)
    monkeypatch.setenv(f"{provider.upper()}_API_KEY", SECRET)
    monkeypatch.setenv(f"{provider.upper()}_MODEL", "some-model-1.5")


class Net:
    """Records what would have been sent and plays back one scripted reply."""

    def __init__(self, status=200, payload=None, error=None):
        self.status, self.payload, self.error, self.sent = status, payload if payload is not None else {}, error, []

    def __call__(self, url, headers, body, timeout):
        self.sent.append({"url": url, "headers": headers, "body": body, "timeout": timeout})
        if self.error:
            raise self.error
        return self.status, self.payload


TOOLS = [{"name": "get_thing", "description": "Gets a thing.", "inputSchema": {"json": {"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]}}}]
CHAT = [{"role": "user", "content": [{"text": "hello"}]},
        {"role": "assistant", "content": [{"text": " "}, {"toolUse": {"toolUseId": "a1", "name": "get_thing", "input": {"n": 2}}}]},
        {"role": "user", "content": [{"toolResult": {"toolUseId": "a1", "content": [{"text": '{"value": 7}'}], "status": "success"}}]}]


# ---------- which provider, and whether it is ready ----------
def test_bedrock_is_the_default_and_each_provider_needs_everything_it_uses(monkeypatch):
    assert llm.provider() == "bedrock" and not llm.enabled()
    monkeypatch.setenv("BEDROCK_MODEL_ID", "m")
    assert llm.enabled()
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    assert not llm.enabled()                                   # Bedrock being set up does not switch on the others
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)
    assert not llm.enabled()
    monkeypatch.setenv("ANTHROPIC_MODEL", "m")
    assert llm.enabled()
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    assert not llm.enabled()
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)
    monkeypatch.setenv("GEMINI_MODEL", "m")
    assert llm.enabled()
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    assert not llm.enabled()
    with pytest.raises(llm.LLMError, match="must be bedrock, anthropic, gemini or demo"):
        llm.converse(CHAT, "s", TOOLS)


def test_the_label_says_where_questions_go_and_never_shows_a_key(monkeypatch):
    use(monkeypatch, "gemini")
    assert llm.label() == "Google Gemini API, model some-model-1.5" and SECRET not in llm.label()
    use(monkeypatch, "anthropic")
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    assert llm.label().startswith("Anthropic API (Claude)") and SECRET not in llm.label()
    monkeypatch.setenv("LLM_PROVIDER", "bedrock")
    assert llm.label().startswith("Amazon Bedrock (")
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert "ANTHROPIC_API_KEY" in llm.not_ready_message() and "ANTHROPIC_MODEL" in llm.not_ready_message()


def test_settings_are_read_safely(monkeypatch):
    assert llm.settings()["max_tokens"] == 1200 and llm.settings()["temperature"] is None and llm.settings()["timeout"] == 60
    monkeypatch.setenv("BEDROCK_MAX_TOKENS", "900")
    assert llm.settings()["max_tokens"] == 900                  # the old setting still counts when the new one is absent
    monkeypatch.setenv("LLM_MAX_TOKENS", "2500")
    monkeypatch.setenv("LLM_TEMPERATURE", "0.3")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "999")
    assert llm.settings()["max_tokens"] == 2500 and llm.settings()["temperature"] == 0.3 and llm.settings()["timeout"] == 300
    monkeypatch.setenv("LLM_MAX_TOKENS", "lots")
    assert llm.settings()["max_tokens"] == 900


# ---------- Anthropic ----------
def test_claude_requests_carry_the_conversation_the_tools_and_the_key_only_in_a_header(monkeypatch):
    use(monkeypatch, "anthropic")
    net = Net(payload={"content": [{"type": "text", "text": "Done."}], "stop_reason": "end_turn", "usage": {"input_tokens": 11, "output_tokens": 4}})
    llm.set_transport(net)
    out = llm.converse(CHAT, "Be brief.", TOOLS)
    sent = net.sent[0]
    assert sent["url"] == "https://api.anthropic.com/v1/messages"
    assert sent["headers"] == {"x-api-key": SECRET, "anthropic-version": "2023-06-01"} and SECRET not in json.dumps(sent["body"]) + sent["url"]
    b = sent["body"]
    assert b["model"] == "some-model-1.5" and b["max_tokens"] == 1200 and b["system"] == "Be brief." and "temperature" not in b
    assert b["tools"] == [{"name": "get_thing", "description": "Gets a thing.", "input_schema": TOOLS[0]["inputSchema"]["json"]}]
    assert b["messages"][1]["content"] == [{"type": "tool_use", "id": "a1", "name": "get_thing", "input": {"n": 2}}]     # the blank text is dropped
    assert b["messages"][2]["content"] == [{"type": "tool_result", "tool_use_id": "a1", "content": '{"value": 7}'}]
    assert out == {"output": {"message": {"role": "assistant", "content": [{"text": "Done."}]}}, "stopReason": "end_turn",
                   "usage": {"inputTokens": 11, "outputTokens": 4}}


def test_claude_replies_become_the_shape_the_assistant_reads():
    r = llm_direct.anthropic_response({"content": [{"type": "text", "text": "Checking."}, {"type": "tool_use", "id": "toolu_1", "name": "get_thing", "input": {"n": 1}}],
                                       "stop_reason": "tool_use", "usage": {"input_tokens": 5, "cache_read_input_tokens": 100, "output_tokens": 9}})
    assert r["output"]["message"]["content"] == [{"text": "Checking."}, {"toolUse": {"toolUseId": "toolu_1", "name": "get_thing", "input": {"n": 1}}}]
    assert r["stopReason"] == "tool_use" and r["usage"] == {"inputTokens": 105, "outputTokens": 9}
    for given, expect in (("max_tokens", "max_tokens"), ("refusal", "guardrail_intervened"), ("stop_sequence", "end_turn"), (None, "end_turn")):
        assert llm_direct.anthropic_response({"content": [], "stop_reason": given})["stopReason"] == expect


def test_a_failed_tool_is_reported_to_claude_as_an_error_and_temperature_is_sent_only_when_set(monkeypatch):
    msgs = [{"role": "user", "content": [{"toolResult": {"toolUseId": "x", "content": [{"text": "{}"}], "status": "error"}}]}]
    assert llm_direct.anthropic_request("m", msgs, "s", None, 100, 0.4)["messages"][0]["content"][0]["is_error"] is True
    assert llm_direct.anthropic_request("m", msgs, "s", None, 100, 0.4)["temperature"] == 0.4 and "tools" not in llm_direct.anthropic_request("m", msgs, "s", None, 100, None)


# ---------- Gemini ----------
def test_gemini_requests_use_its_roles_parts_and_a_name_for_each_function_response(monkeypatch):
    use(monkeypatch, "gemini")
    net = Net(payload={"candidates": [{"content": {"parts": [{"text": "Fine."}]}, "finishReason": "STOP"}], "usageMetadata": {"promptTokenCount": 8, "candidatesTokenCount": 2, "thoughtsTokenCount": 30}})
    llm.set_transport(net)
    chat = [CHAT[0], {"role": "assistant", "content": [{"toolUse": {"toolUseId": "a1", "name": "get_thing", "input": {"n": 2}, "thoughtSignature": "SIG-A"}}]}, CHAT[2]]
    out = llm.converse(chat, "Be brief.", TOOLS)
    sent = net.sent[0]
    assert sent["url"] == "https://generativelanguage.googleapis.com/v1beta/models/some-model-1.5:generateContent"
    assert sent["headers"] == {"x-goog-api-key": SECRET} and SECRET not in json.dumps(sent["body"]) + sent["url"]
    b = sent["body"]
    assert b["systemInstruction"] == {"parts": [{"text": "Be brief."}]} and b["generationConfig"] == {"maxOutputTokens": 1200}
    assert [c["role"] for c in b["contents"]] == ["user", "model", "user"]
    assert b["contents"][1]["parts"] == [{"functionCall": {"name": "get_thing", "args": {"n": 2}}, "thoughtSignature": "SIG-A"}]      # handed back where it came
    assert b["contents"][2]["parts"] == [{"functionResponse": {"name": "get_thing", "response": {"value": 7}}}]
    assert b["tools"] == [{"functionDeclarations": [{"name": "get_thing", "description": "Gets a thing.", "parameters": {"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]}}]}]
    assert out["usage"] == {"inputTokens": 8, "outputTokens": 32} and out["stopReason"] == "end_turn"          # thinking is billed, so it is counted


def test_a_tool_result_that_is_not_an_object_or_is_an_error_still_reaches_gemini_as_an_object():
    assert llm_direct._as_object("[1, 2]", "success") == {"result": [1, 2]}
    assert llm_direct._as_object("plain words", "success") == {"result": "plain words"}
    assert llm_direct._as_object('{"error": "Ask them first."}', "error") == {"error": "Ask them first."}


def test_gemini_replies_keep_the_signature_give_each_call_an_id_and_drop_thought_summaries():
    payload = {"candidates": [{"content": {"parts": [{"text": "I will look.", "thought": True},
                                                     {"functionCall": {"name": "get_thing", "args": {"n": 3}}, "thoughtSignature": "SIG-1"},
                                                     {"functionCall": {"name": "get_thing", "args": {"n": 4}}}]}, "finishReason": "STOP"}],
               "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 1}}
    r = llm_direct.gemini_response(payload, TOOLS)
    calls = [b["toolUse"] for b in r["output"]["message"]["content"]]
    assert r["stopReason"] == "tool_use" and [c["input"] for c in calls] == [{"n": 3}, {"n": 4}]
    assert calls[0]["thoughtSignature"] == "SIG-1" and "thoughtSignature" not in calls[1] and calls[0]["toolUseId"] != calls[1]["toolUseId"]
    assert not any("text" in b for b in r["output"]["message"]["content"])


def test_gemini_stop_reasons_and_blocks():
    one = lambda reason, parts=({"text": "x"},): {"candidates": [{"content": {"parts": list(parts)}, "finishReason": reason}]}
    assert llm_direct.gemini_response(one("STOP"), [])["stopReason"] == "end_turn"
    assert llm_direct.gemini_response(one("MAX_TOKENS"), [])["stopReason"] == "max_tokens"
    for reason in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"):
        assert llm_direct.gemini_response(one(reason), [])["stopReason"] == "guardrail_intervened"
    assert llm_direct.gemini_response({"promptFeedback": {"blockReason": "SAFETY"}}, [])["stopReason"] == "guardrail_intervened"
    assert llm_direct.gemini_response({}, [])["output"]["message"]["content"] == []


def test_every_real_tool_can_be_declared_to_gemini_and_free_form_objects_round_trip_as_json_text():
    specs = assistant._specs()
    decls, paths = llm_direct._gemini_tools(specs)
    allowed_keys = {"type", "description", "enum", "format", "nullable", "properties", "required", "items"}

    def walk(node):
        assert set(node) <= allowed_keys, set(node) - allowed_keys
        if node["type"] == "object":
            assert node["properties"], "an object schema with nothing in it"
            for v in node["properties"].values():
                walk(v)
        if node["type"] == "array":
            walk(node["items"])
    for d in decls:
        if "parameters" in d:
            walk(d["parameters"])
    assert len(decls) == len(specs) and ["volume_response"] in paths["find_opportunities"] and ["scope"] in paths["find_opportunities"]
    # the model gives the free-form parts as JSON text; the tool gets objects
    given = {"goal": "cm", "volume_response": '{"price_change_pct": -1.2}', "scope": '{"chain": ["A"]}', "levers": ["price_change_pct"]}
    r = llm_direct.gemini_response({"candidates": [{"content": {"parts": [{"functionCall": {"name": "find_opportunities", "args": given}}]}}]}, specs)
    got = r["output"]["message"]["content"][0]["toolUse"]["input"]
    assert got["volume_response"] == {"price_change_pct": -1.2} and got["scope"] == {"chain": ["A"]} and got["goal"] == "cm" and got["levers"] == ["price_change_pct"]
    again = llm_direct.gemini_response({"candidates": [{"content": {"parts": [{"functionCall": {"name": "find_opportunities", "args": {"volume_response": "not json"}}}]}}]}, specs)
    assert again["output"]["message"]["content"][0]["toolUse"]["input"]["volume_response"] == "not json"     # left as it is, so the tool can say what is wrong


def test_nested_free_form_objects_inside_a_list_are_restored_too():
    tools = [{"name": "t", "inputSchema": {"json": {"type": "object", "properties": {"rows": {"type": "array", "items": {"type": "object", "properties": {"extra": {"type": "object"}}}}}}}}]
    _, paths = llm_direct._gemini_tools(tools)
    assert paths["t"] == [["rows", "*", "extra"]]
    r = llm_direct.gemini_response({"candidates": [{"content": {"parts": [{"functionCall": {"name": "t", "args": {"rows": [{"extra": '{"a": 1}'}, {"extra": '{"b": 2}'}]}}}]}}]}, tools)
    assert r["output"]["message"]["content"][0]["toolUse"]["input"] == {"rows": [{"extra": {"a": 1}}, {"extra": {"b": 2}}]}


def test_a_tool_with_no_inputs_is_declared_without_parameters():
    decls, _ = llm_direct._gemini_tools([{"name": "ping", "description": "d", "inputSchema": {"json": {"type": "object", "properties": {}}}}])
    assert decls == [{"name": "ping", "description": "d"}]


# ---------- errors never carry a key or the provider's text ----------
@pytest.mark.parametrize("provider", ["anthropic", "gemini"])
def test_failures_say_what_to_do_and_never_show_the_key(monkeypatch, provider):
    use(monkeypatch, provider)
    cases = {401: "was not accepted", 403: "was not accepted", 404: "model was not found", 400: "did not accept the request",
             429: "busy", 500: "could not answer just now", 529: "could not answer just now"}
    for status, words in cases.items():
        llm.set_transport(Net(status=status, payload={"error": {"message": f"bad key {SECRET}"}}))
        with pytest.raises(llm.LLMError) as err:
            llm.converse(CHAT, "s", TOOLS)
        assert words in str(err.value) and SECRET not in str(err.value) and "bad key" not in str(err.value)
    for boom in (urllib.error.URLError(f"cannot reach with {SECRET}"), TimeoutError(SECRET), ConnectionResetError(SECRET), ValueError(SECRET)):
        llm.set_transport(Net(error=boom))
        with pytest.raises(llm.LLMError, match="could not reach") as err:
            llm.converse(CHAT, "s", TOOLS)
        assert SECRET not in str(err.value) and err.value.__cause__ is None
    llm.set_transport(Net(payload={"content": "not a list", "usage": 5} if provider == "anthropic" else {"candidates": "oops"}))
    with pytest.raises(llm.LLMError, match="could not read") as err:
        llm.converse(CHAT, "s", TOOLS)
    assert SECRET not in str(err.value)


def test_a_model_name_that_could_change_the_address_is_refused_before_anything_is_sent(monkeypatch):
    use(monkeypatch, "gemini")
    net = Net()
    llm.set_transport(net)
    for bad in ("../v1/other", "m?key=x", "m/evil", "m m", ""):
        monkeypatch.setenv("GEMINI_MODEL", bad or " ")
        with pytest.raises(llm.LLMError):
            llm.converse(CHAT, "s", TOOLS)
    assert net.sent == []


def test_an_http_error_from_the_real_transport_keeps_only_the_status(monkeypatch):
    def refuse(req, timeout):
        raise urllib.error.HTTPError("https://x", 401, "no", {}, None)
    monkeypatch.setattr(llm.urllib.request, "urlopen", refuse)
    assert llm._urllib_post("https://x", {"x-api-key": SECRET}, {}, 5) == (401, {})

    class Reply:
        status = 200

        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b'{"ok": true}'
    seen = {}

    def fine(req, timeout):
        seen["headers"], seen["timeout"] = dict(req.header_items()), timeout
        return Reply()
    monkeypatch.setattr(llm.urllib.request, "urlopen", fine)
    assert llm._urllib_post("https://x", {"x-api-key": "k"}, {"a": 1}, 7) == (200, {"ok": True})
    assert seen["timeout"] == 7 and seen["headers"]["X-api-key"] == "k" and seen["headers"]["Content-type"] == "application/json"
