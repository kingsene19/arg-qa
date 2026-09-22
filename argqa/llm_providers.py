"""Request-scoped credentials and adapters for the supported model APIs."""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Literal

from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator


Provider = Literal["openai", "anthropic", "groq", "openrouter"]
PROVIDERS = {
    "openai": {"name": "OpenAI", "default_model": "gpt-4.1-mini",
               "models": [{"id": "gpt-4.1-mini", "name": "GPT-4.1 Mini"},
                          {"id": "gpt-4.1", "name": "GPT-4.1"}],
               "endpoint": "https://api.openai.com/v1/chat/completions"},
    "anthropic": {"name": "Anthropic", "default_model": "claude-sonnet-4-6",
                  "models": [{"id": "claude-sonnet-4-6", "name": "Claude Sonnet 4.6"},
                             {"id": "claude-haiku-4-5-20251001", "name": "Claude Haiku 4.5"}],
                  "endpoint": "https://api.anthropic.com/v1/messages"},
    "groq": {"name": "Groq", "default_model": "openai/gpt-oss-120b",
             "models": [{"id": "openai/gpt-oss-120b", "name": "GPT-OSS 120B"},
                        {"id": "llama-3.3-70b-versatile", "name": "Llama 3.3 70B"}],
             "endpoint": "https://api.groq.com/openai/v1/chat/completions"},
    "openrouter": {"name": "OpenRouter", "default_model": "openai/gpt-4.1-mini",
                   "models": [{"id": "openai/gpt-4.1-mini", "name": "OpenAI · GPT-4.1 Mini"},
                              {"id": "anthropic/claude-haiku-4.5", "name": "Anthropic · Claude Haiku 4.5"}],
                   "endpoint": "https://openrouter.ai/api/v1/chat/completions"},
}


class InterpreterError(RuntimeError):
    """A safe, user-facing provider error; never include a raw HTTP response."""


class LLMOptions(BaseModel):
    provider: Provider | None = None
    api_key: SecretStr | None = Field(default=None, exclude=True, repr=False)
    model: str | None = Field(default=None, min_length=1, max_length=200)

    @field_validator("api_key")
    @classmethod
    def validate_key(cls, value):
        if value is not None:
            key = value.get_secret_value().strip()
            if not key or len(key) > 4096 or any(ord(c) < 33 or ord(c) > 126 for c in key):
                raise ValueError("Enter a valid API key without spaces or control characters.")
            return SecretStr(key)
        return value

    @field_validator("model")
    @classmethod
    def validate_model(cls, value):
        if value is not None:
            value = value.strip()
            if not value or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]*", value):
                raise ValueError("Enter a valid model ID.")
        return value

    @model_validator(mode="after")
    def validate_configuration(self):
        if self.provider is None and (self.api_key is not None or self.model is not None):
            raise ValueError("Select an AI provider with your API key and model.")
        if self.provider is not None and self.api_key is None:
            raise ValueError("Enter an API key for the selected provider.")
        return self


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # A provider must never redirect the user's credentials to another host.
        return None


_opener = urllib.request.build_opener(_NoRedirects())


def _request_json(request, name, timeout=60, limit=4_000_000):
    try:
        with _opener.open(request, timeout=timeout) as response:
            raw = response.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("Response too large")
        return json.loads(raw)
    except urllib.error.HTTPError as error:
        reasons = {
            400: f"{name} rejected the request. Check that the selected model supports tool calling.",
            401: f"{name} rejected the API key. Check your key in AI settings.",
            402: f"{name} requires more credits to complete this request.",
            403: f"{name} denied access to the selected model.",
            404: f"The selected {name} model was not found.",
            413: f"The request is too large for the selected {name} model.",
            429: f"{name}'s rate or quota limit was reached. Try again shortly.",
        }
        raise InterpreterError(reasons.get(error.code, f"{name} is unavailable. Please try again.")) from None
    except (OSError, ValueError, TypeError):
        raise InterpreterError(f"{name} did not return a complete, valid response. Please try again.") from None


class ProviderClient:
    def __init__(self, provider, api_key, model):
        self.provider = provider
        self.name = PROVIDERS[provider]["name"]
        self.model = model
        self._api_key = SecretStr(api_key)

    def complete(self, messages, tools=None, tool_choice=None, max_tokens=4096, timeout=60):
        try:
            if self.provider == "anthropic":
                payload = self._anthropic_payload(messages, tools, tool_choice, max_tokens)
                headers = {"x-api-key": self._api_key.get_secret_value(), "anthropic-version": "2023-06-01"}
            else:
                payload = {"model": self.model, "messages": messages}
                token_parameter = "max_tokens" if self.provider == "openrouter" else "max_completion_tokens"
                payload[token_parameter] = max_tokens
                if self.provider == "groq":
                    payload["temperature"] = 0
                if tools:
                    payload.update(tools=tools, tool_choice=tool_choice or "required")
                    if self.provider == "openrouter":
                        payload["provider"] = {"require_parameters": True}
                    else:
                        payload["parallel_tool_calls"] = False
                headers = {"Authorization": "Bearer " + self._api_key.get_secret_value()}
            headers.update({"Content-Type": "application/json", "User-Agent": "ArgQA/2.0"})
            request = urllib.request.Request(PROVIDERS[self.provider]["endpoint"],
                                             data=json.dumps(payload).encode(), headers=headers)
            response = _request_json(request, self.name, timeout=timeout)
            return self._normalize_response(response)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise InterpreterError(f"{self.name} did not return a complete, valid response. Your graph has not changed.") from None

    def _anthropic_payload(self, messages, tools, tool_choice, max_tokens):
        system = []
        converted = []
        for message in messages:
            role = message["role"]
            if role == "system":
                system.append(message["content"])
                continue
            if role == "tool":
                role = "user"
                content = [{"type": "tool_result", "tool_use_id": message["tool_call_id"],
                            "content": message["content"]}]
            elif message.get("_anthropic_content"):
                content = message["_anthropic_content"]
            else:
                content = [{"type": "text", "text": message["content"]}] if message.get("content") else []
                for call in message.get("tool_calls", []):
                    content.append({"type": "tool_use", "id": call["id"],
                                    "name": call["function"]["name"],
                                    "input": json.loads(call["function"]["arguments"])})
            if converted and converted[-1]["role"] == role:
                converted[-1]["content"].extend(content)
            else:
                converted.append({"role": role, "content": content})
        payload = {"model": self.model, "max_tokens": max_tokens, "messages": converted}
        if system:
            payload["system"] = "\n\n".join(system)
        if tools:
            payload["tools"] = [{"name": tool["function"]["name"],
                                 "description": tool["function"].get("description", ""),
                                 "input_schema": tool["function"]["parameters"]} for tool in tools]
            if isinstance(tool_choice, dict):
                choice = {"type": "tool", "name": tool_choice["function"]["name"]}
            else:
                choice = {"type": {"required": "any", "auto": "auto", "none": "none"}.get(tool_choice, "any")}
            if choice["type"] != "none":
                choice["disable_parallel_tool_use"] = True
            payload["tool_choice"] = choice
        return payload

    def _normalize_response(self, response):
        if self.provider == "anthropic":
            if response.get("stop_reason") not in {"end_turn", "tool_use", "stop_sequence"}:
                raise ValueError("Incomplete model response")
            content = response["content"]
            if not isinstance(content, list):
                raise ValueError("Invalid model response")
            text = "\n".join(block["text"] for block in content if block["type"] == "text")
            calls = [{"id": block["id"], "type": "function", "function": {
                "name": block["name"], "arguments": json.dumps(block["input"])}}
                for block in content if block["type"] == "tool_use"]
            message = {"role": "assistant", "content": text or None, "tool_calls": calls,
                       "_anthropic_content": content}
        else:
            choice = response["choices"][0]
            if choice.get("finish_reason") not in {"stop", "tool_calls"}:
                raise ValueError("Incomplete model response")
            message = choice["message"]
        if not isinstance(message, dict):
            raise ValueError("Invalid model response")
        if message.get("content") is not None and not isinstance(message["content"], str):
            raise ValueError("Invalid message content")
        calls = message.get("tool_calls") or []
        if not isinstance(calls, list):
            raise ValueError("Invalid tool calls")
        for call in calls:
            if not all(isinstance(value, str) and value for value in
                       (call["id"], call["function"]["name"], call["function"]["arguments"])):
                raise ValueError("Invalid tool call")
        return message


def create_client(provider=None, api_key=None, model=None):
    """Explicit providers use only the supplied key; legacy callers can use server env."""
    explicit_provider = provider is not None
    provider = provider or os.environ.get("ARGQA_INTERPRETER", "groq")
    if provider not in PROVIDERS:
        raise InterpreterError("Select OpenAI, Anthropic, Groq, or OpenRouter in AI settings.")
    if isinstance(api_key, SecretStr):
        api_key = api_key.get_secret_value()
    if api_key is None and not explicit_provider:
        api_key = os.environ.get(provider.upper() + "_API_KEY")
    key = api_key.strip() if isinstance(api_key, str) else ""
    if not key or len(key) > 4096 or any(ord(c) < 33 or ord(c) > 126 for c in key):
        raise InterpreterError(f"Enter a valid {PROVIDERS[provider]['name']} API key in AI settings.")
    selected_model = model or (None if explicit_provider else os.environ.get(provider.upper() + "_QUERY_MODEL"))
    selected_model = selected_model or PROVIDERS[provider]["default_model"]
    if not isinstance(selected_model, str) or len(selected_model) > 200 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]*", selected_model):
        raise InterpreterError("Enter a valid model ID in AI settings.")
    return ProviderClient(provider, key, selected_model)


def provider_metadata():
    return [{"id": provider, "name": config["name"], "default_model": config["default_model"],
             "models": [dict(model) for model in config["models"]]}
            for provider, config in PROVIDERS.items()]


def openrouter_models():
    return [dict(model) for model in PROVIDERS["openrouter"]["models"]]
