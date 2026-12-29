"""Thin wrapper around the Gemini API plus JSON parsing and retry.

Any object with a ``chat(messages) -> str`` method can be used as the
LLM, which keeps the rest of the code independent of the provider.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Callable, Protocol, TypeVar

from pydantic import ValidationError

import prompts

T = TypeVar("T")

DEFAULT_MODEL = "gemini-3.5-flash-lite"
DEFAULT_MAX_OUTPUT_TOKENS = 3500
MAX_ATTEMPTS = 2  # first try + one retry with stricter instructions


class LLMError(RuntimeError):
    """Raised when the LLM cannot be reached or keeps returning invalid output."""

    def __init__(self, message: str, raw_response: str | None = None):
        super().__init__(message)
        self.raw_response = raw_response


class ChatLLM(Protocol):
    def chat(self, messages: list[dict]) -> str: ...


def _create_gemini_client(api_key: str):
    from google import genai

    return genai.Client(api_key=api_key)


class GeminiLLM:
    """Stateless chat-completion client for the Google Gemini Interactions API."""

    def __init__(self) -> None:
        from dotenv import load_dotenv

        load_dotenv()
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if not api_key or api_key == "your_gemini_api_key":
            raise LLMError(
                "GEMINI_API_KEY is not set. Copy .env.example to .env and add your "
                "Gemini API key from https://aistudio.google.com/apikey."
            )
        self.model = os.getenv("GEMINI_MODEL", "").strip() or DEFAULT_MODEL
        try:
            self.max_output_tokens = int(
                os.getenv("GEMINI_MAX_OUTPUT_TOKENS", str(DEFAULT_MAX_OUTPUT_TOKENS))
            )
        except ValueError as exc:
            raise LLMError("GEMINI_MAX_OUTPUT_TOKENS must be a positive integer.") from exc
        if self.max_output_tokens <= 0:
            raise LLMError("GEMINI_MAX_OUTPUT_TOKENS must be a positive integer.")
        self._client = _create_gemini_client(api_key)

    def chat(self, messages: list[dict]) -> str:
        system_instructions = []
        conversation = []
        for message in messages:
            role = message["role"]
            content = message["content"]
            if role == "system":
                system_instructions.append(content)
            elif role in {"user", "assistant"}:
                speaker = "Assistant" if role == "assistant" else "User"
                conversation.append(f"{speaker}:\n{content}")
            else:
                raise LLMError(f"Unsupported message role for Gemini: {role!r}")

        input_text = "\n\n".join(conversation)
        system_instruction = "\n\n".join(system_instructions)
        try:
            interaction = self._client.interactions.create(
                model=self.model,
                input=input_text,
                system_instruction=system_instruction,
                store=False,
                response_format={"type": "text", "mime_type": "application/json"},
                generation_config={"max_output_tokens": self.max_output_tokens},
                timeout=180,
            )
            content = interaction.output_text
        except Exception as exc:  # network, auth, model not available, rate limit...
            raise LLMError(f"Gemini request to '{self.model}' failed: {exc}") from exc

        if not content or not content.strip():
            raise LLMError(f"Gemini model '{self.model}' returned an empty response.")
        return content


# --------------------------------------------------------------------------- #
# JSON extraction + validated generation                                      #
# --------------------------------------------------------------------------- #
_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def extract_json(text: str) -> Any:
    """Parse JSON from an LLM reply, tolerating code fences and stray text around it."""
    text = text.strip()
    fenced = _FENCE_RE.search(text)
    if fenced:
        text = fenced.group(1).strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    starts = [i for i in (text.find("{"), text.find("[")) if i != -1]
    if not starts:
        raise ValueError("response does not contain a JSON object")
    start = min(starts)
    end = max(text.rfind("}"), text.rfind("]"))
    if end <= start:
        raise ValueError("response contains an incomplete JSON object (possibly truncated)")
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON: {exc}") from exc


def format_error(exc: Exception, limit: int = 10) -> str:
    """Readable, compact error text that can be shown to users and sent back to the LLM."""
    if isinstance(exc, ValidationError):
        lines = []
        for err in exc.errors()[:limit]:
            loc = ".".join(str(p) for p in err["loc"]) or "(root)"
            lines.append(f"- {loc}: {err['msg']}")
        if exc.error_count() > limit:
            lines.append(f"- ... and {exc.error_count() - limit} more errors")
        return "\n".join(lines)
    return f"- {exc}"


def generate_validated(
    llm: ChatLLM,
    system: str,
    user: str,
    validate: Callable[[Any], T],
    step_name: str,
    attempts: int = MAX_ATTEMPTS,
) -> T:
    """Call the LLM, parse + validate its JSON, and retry with error feedback.

    Raises ``LLMError`` with a clear message if every attempt fails.
    """
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    raw = ""
    error_text = ""
    for _ in range(attempts):
        raw = llm.chat(messages)
        try:
            return validate(extract_json(raw))
        except (ValueError, ValidationError) as exc:
            error_text = format_error(exc)
            messages = messages + [
                {"role": "assistant", "content": raw},
                {"role": "user", "content": prompts.retry_prompt(error_text)},
            ]

    raise LLMError(
        f"{step_name} failed: the LLM returned invalid output {attempts} times.\n"
        f"Last validation error:\n{error_text}",
        raw_response=raw,
    )
