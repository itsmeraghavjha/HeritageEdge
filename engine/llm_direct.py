"""Translates the assistant's Converse-shaped conversation to and from the Anthropic Messages API and the Gemini
generateContent API. Pure functions: no network, no keys, no settings (see `llm.py`).

Built from the providers' documentation and checked only against stand-ins in the tests, not against the live services.

Converse shape used by the assistant:
  messages  [{"role": "user"|"assistant", "content": [{"text"} | {"toolUse": {toolUseId, name, input}} | {"toolResult": {toolUseId, content: [{"text"}], status}}]}]
  tools     [{"name", "description", "inputSchema": {"json": <JSON schema>}}]
  response  {"output": {"message": {...}}, "stopReason": "end_turn"|"tool_use"|"max_tokens"|"guardrail_intervened", "usage": {inputTokens, outputTokens}}
"""
import json
import uuid


def _result_text(result):
    return "".join(c.get("text", "") for c in result.get("content", []) if isinstance(c, dict))


# ---------------------------------------------------------------- Anthropic
def _anthropic_blocks(content):
    out = []
    for b in content:
        if "text" in b:
            if b["text"].strip():                                          # the API refuses empty text blocks
                out.append({"type": "text", "text": b["text"]})
        elif "toolUse" in b:
            t = b["toolUse"]
            out.append({"type": "tool_use", "id": t["toolUseId"], "name": t["name"], "input": t.get("input") or {}})
        elif "toolResult" in b:
            r = b["toolResult"]
            block = {"type": "tool_result", "tool_use_id": r["toolUseId"], "content": _result_text(r)}
            if r.get("status") == "error":
                block["is_error"] = True
            out.append(block)
    return out


def anthropic_request(model, messages, system, tools, max_tokens, temperature):
    body = {"model": model, "max_tokens": max_tokens, "system": system,
            "messages": [{"role": m["role"], "content": blocks} for m in messages if (blocks := _anthropic_blocks(m["content"]))]}
    if tools:
        body["tools"] = [{"name": t["name"], "description": t.get("description", ""), "input_schema": t["inputSchema"]["json"]} for t in tools]
    if temperature is not None:
        body["temperature"] = temperature
    return body


_ANTHROPIC_STOP = {"end_turn": "end_turn", "stop_sequence": "end_turn", "tool_use": "tool_use", "max_tokens": "max_tokens",
                   "refusal": "guardrail_intervened"}


def anthropic_response(payload):
    content = []
    for b in payload.get("content") or []:
        if b.get("type") == "text" and b.get("text"):
            content.append({"text": b["text"]})
        elif b.get("type") == "tool_use":
            content.append({"toolUse": {"toolUseId": b["id"], "name": b["name"], "input": b.get("input") or {}}})
    usage = payload.get("usage") or {}
    return {"output": {"message": {"role": "assistant", "content": content}},
            "stopReason": _ANTHROPIC_STOP.get(payload.get("stop_reason"), "end_turn"),
            "usage": {"inputTokens": usage.get("input_tokens", 0) + usage.get("cache_read_input_tokens", 0) + usage.get("cache_creation_input_tokens", 0),
                      "outputTokens": usage.get("output_tokens", 0)}}


# ---------------------------------------------------------------- Gemini
GEMINI_KEEP = ("type", "description", "enum", "format", "nullable")


def _gemini_schema(node, path, found):
    """A JSON schema cut to what Gemini's function declarations take. An object with no named properties is declared as text
    holding JSON (Gemini may refuse an empty object schema); `found` records where, so the call can be turned back."""
    if node.get("type") == "object" and not node.get("properties"):
        found.append(path)
        return {"type": "string", "description": ((node.get("description") or "") + " Give this as JSON object text, for example {\"name\": [\"value\"]}.").strip()}
    out = {k: node[k] for k in GEMINI_KEEP if k in node}
    if node.get("type") == "object":
        out["properties"] = {k: _gemini_schema(v, path + [k], found) for k, v in node["properties"].items()}
        if node.get("required"):
            out["required"] = [r for r in node["required"] if r in out["properties"]]
    if node.get("type") == "array":
        out["items"] = _gemini_schema(node.get("items") or {"type": "string"}, path + ["*"], found)
    return out


def _gemini_tools(tools):
    declarations, paths = [], {}
    for t in tools or []:
        found = []
        params = _gemini_schema(t["inputSchema"]["json"], [], found)
        decl = {"name": t["name"], "description": t.get("description", "")}
        if params.get("properties"):                                        # a tool with no inputs takes no parameters block
            decl["parameters"] = params
        declarations.append(decl)
        paths[t["name"]] = found
    return declarations, paths


def _restore(value, path):
    """Turn the JSON text the model gave back into the object the tool expects, at a recorded path."""
    if not path:
        if isinstance(value, str):
            try:
                loaded = json.loads(value)
                return loaded if isinstance(loaded, dict) else value
            except ValueError:
                return value
        return value
    head, rest = path[0], path[1:]
    if head == "*" and isinstance(value, list):
        return [_restore(v, rest) for v in value]
    if isinstance(value, dict) and head in value:
        value[head] = _restore(value[head], rest)
    return value


def _as_object(text, status):
    try:
        loaded = json.loads(text)
    except ValueError:
        loaded = text
    if status == "error":
        return {"error": loaded.get("error", loaded) if isinstance(loaded, dict) else loaded}
    return loaded if isinstance(loaded, dict) else {"result": loaded}      # a function response must be an object


def gemini_request(messages, system, tools, max_tokens, temperature):
    names, contents = {}, []
    for m in messages:
        parts = []
        for b in m["content"]:
            if "text" in b:
                if b["text"].strip():
                    parts.append({"text": b["text"]})
            elif "toolUse" in b:
                t = b["toolUse"]
                names[t["toolUseId"]] = t["name"]
                part = {"functionCall": {"name": t["name"], "args": t.get("input") or {}}}
                if t.get("thoughtSignature"):                               # Gemini 3 needs this back, in the same part, or answers 400
                    part["thoughtSignature"] = t["thoughtSignature"]
                parts.append(part)
            elif "toolResult" in b:
                r = b["toolResult"]
                parts.append({"functionResponse": {"name": names.get(r["toolUseId"], "tool"), "response": _as_object(_result_text(r), r.get("status"))}})
        if parts:
            contents.append({"role": "model" if m["role"] == "assistant" else "user", "parts": parts})
    config = {"maxOutputTokens": max_tokens}
    if temperature is not None:
        config["temperature"] = temperature
    body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents, "generationConfig": config}
    declarations, _ = _gemini_tools(tools)
    if declarations:
        body["tools"] = [{"functionDeclarations": declarations}]
    return body


_GEMINI_BLOCKED = {"SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "IMAGE_SAFETY", "RECITATION"}


def gemini_response(payload, tools):
    _, paths = _gemini_tools(tools)
    usage = payload.get("usageMetadata") or {}
    out_usage = {"inputTokens": usage.get("promptTokenCount", 0), "outputTokens": usage.get("candidatesTokenCount", 0) + usage.get("thoughtsTokenCount", 0)}
    message = {"role": "assistant", "content": []}
    if (payload.get("promptFeedback") or {}).get("blockReason"):
        return {"output": {"message": message}, "stopReason": "guardrail_intervened", "usage": out_usage}
    candidates = payload.get("candidates") or []
    cand = candidates[0] if candidates else {}
    for p in (cand.get("content") or {}).get("parts") or []:
        if p.get("thought") is True:                                        # a summary of its thinking, not an answer
            continue
        if p.get("functionCall"):
            fc = p["functionCall"]
            tool = {"toolUseId": fc.get("id") or f"gemini_{uuid.uuid4().hex[:10]}", "name": fc["name"],
                    "input": _restore_args(fc.get("args") or {}, paths.get(fc["name"], []))}
            sig = p.get("thoughtSignature") or p.get("thought_signature")
            if sig:
                tool["thoughtSignature"] = sig
            message["content"].append({"toolUse": tool})
        elif p.get("text"):
            message["content"].append({"text": p["text"]})
    reason = cand.get("finishReason")
    if any("toolUse" in b for b in message["content"]):
        stop = "tool_use"
    elif reason in _GEMINI_BLOCKED:
        stop = "guardrail_intervened"
    elif reason == "MAX_TOKENS":
        stop = "max_tokens"
    else:
        stop = "end_turn"
    return {"output": {"message": message}, "stopReason": stop, "usage": out_usage}


def _restore_args(args, paths):
    for path in paths:
        args = _restore(args, path) if path else args
    return args
