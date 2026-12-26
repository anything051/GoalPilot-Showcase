"""Offline scripted responses only."""
from __future__ import annotations
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Protocol

from .budget import TokenUsage
from .models import (
    ROLES,
    ModelReply,
    ModelRequest,
    canonical_json,
    json_clone,
)


class ModelProviderError(RuntimeError):
    """Safe provider error that never embeds credentials or raw payloads."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class ModelTransportError(ModelProviderError):
    def __init__(self, code: str, *, raw_body: str | None = None) -> None:
        super().__init__(code)
        self.raw_body = raw_body


class ModelProtocolError(ModelProviderError):
    pass


class CredentialError(ModelProviderError):
    pass


class ModelClient(Protocol):
    provider: str
    simulated: bool
    model_name: str

    def complete(self, request: ModelRequest) -> ModelReply: ...


def make_reply(
    payload_or_text: Mapping[str, Any] | str,
    *,
    prompt_tokens: int | None = 12,
    completion_tokens: int | None = 6,
    total_tokens: int | None = None,
    model: str = "offline_stub",
    provider: str = "offline_stub",
    elapsed_ms: int | None = 0,
) -> ModelReply:
    """Build a scripted reply with explicit usage for offline tests."""

    if isinstance(payload_or_text, Mapping):
        content = canonical_json(dict(payload_or_text))
    elif isinstance(payload_or_text, str):
        content = payload_or_text
    else:
        raise TypeError("payload_or_text must be a mapping or string")
    return ModelReply(
        content=content,
        usage=TokenUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
        ),
        model=model,
        elapsed_ms=elapsed_ms,
        provider=provider,
    )


class ScriptedModel:
    """Offline deterministic test substitute; never reads credentials or network."""

    provider = "offline_stub"
    simulated = True
    model_name = "offline_stub"

    def __init__(
        self,
        responses: Mapping[str, Any] | Callable[[ModelRequest], Any],
    ) -> None:
        self.requests: list[ModelRequest] = []
        self._handler: Callable[[ModelRequest], Any] | None = None
        self._queues: dict[str, list[Any]] = {}
        if callable(responses):
            self._handler = responses
            return
        if not isinstance(responses, Mapping):
            raise TypeError("responses must be a mapping or callable")
        for role, value in responses.items():
            if role not in ROLES:
                raise ValueError(f"unknown scripted role: {role}")
            if isinstance(value, (list, tuple)):
                self._queues[role] = list(value)
            else:
                self._queues[role] = [value]

    def complete(self, request: ModelRequest) -> ModelReply:
        if not isinstance(request, ModelRequest):
            raise TypeError("request must be ModelRequest")
        self.requests.append(request)
        if self._handler is not None:
            item = self._handler(request)
        else:
            queue = self._queues.get(request.role, [])
            if not queue:
                raise ModelProtocolError("missing_scripted_response")
            item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, ModelReply):
            return item
        if isinstance(item, Mapping) or isinstance(item, str):
            return make_reply(item)
        raise ModelProtocolError("invalid_scripted_response")
