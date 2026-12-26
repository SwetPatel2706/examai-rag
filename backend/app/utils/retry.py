"""Shared error handling for structured Gemini calls (chat, quiz and flashcard
generation; see the LLM usage guidance in backend/agents.md).

Every call gets at most one retry:

- an answer that fails validation is sent back with the exact error;
- a temporary service failure (overload, timeout, a short rate limit) repeats
  the same prompt after a pause;
- anything else, such as a rejected API key, fails at once.
"""
import logging
import re
import time
from collections.abc import Callable
from typing import TypeVar

import httpx
from fastapi import HTTPException
from google.genai.errors import APIError
from pydantic import BaseModel, ValidationError

from app.utils.gemini_client import GeminiClient, StructuredOutputError

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

_TEMPORARY_STATUS = {408, 429, 500, 502, 503, 504}
_DEFAULT_WAIT_SECONDS = 1.0
# The request holds a worker thread and a student is watching: for a longer
# wait it is better to say "busy" at once.
_MAX_WAIT_SECONDS = 5.0


def error_aware_retry_prompt(prompt: str, error: StructuredOutputError, *, instruction: str | None = None) -> str:
    """Rebuild *prompt* for a retry, including the verbatim error and the bad
    response so the second attempt has the context it needs."""
    text = (
        prompt
        + "\n\nYour previous response failed validation. "
        + f"Verbatim validation error: {error}\nPrevious full response:\n{error.raw_response}\n"
        + "Return only valid JSON."
    )
    if instruction:
        text += " " + instruction
    return text


def generate_json_with_retry(
    llm: GeminiClient,
    prompt: str,
    schema: type[T],
    *,
    http_error_detail: str,
    validate: Callable[[T], None] | None = None,
    retry_instruction: str | None = None,
) -> T:
    """Call ``llm.generate_json`` with one retry. *validate* runs on the parsed
    output and may raise ``StructuredOutputError`` (e.g. marker or count
    checks). Raises 503 when Gemini is rate limited, otherwise 502 with
    *http_error_detail*."""
    for attempt in (1, 2):
        try:
            output = llm.generate_json(prompt, schema)
            if validate is not None:
                validate(output)
            return output
        except Exception as exc:
            error = exc
        logger.warning("Gemini call failed (attempt %d of 2): %s", attempt, _describe(error))
        if attempt == 2:
            break
        if isinstance(error, StructuredOutputError):
            prompt = error_aware_retry_prompt(prompt, error, instruction=retry_instruction)
            continue
        wait = _wait_before_retry(error)
        if wait is None:
            break
        time.sleep(wait)

    if isinstance(error, APIError) and error.code == 429:
        raise HTTPException(
            status_code=503,
            detail="The AI service is busy right now. Please try again in a minute.",
            headers={"Retry-After": "60"},
        ) from error
    raise HTTPException(status_code=502, detail=http_error_detail) from error


def _wait_before_retry(error: Exception) -> float | None:
    """Seconds to wait, or None when a retry would not help."""
    if isinstance(error, httpx.TransportError):  # includes timeouts
        return _DEFAULT_WAIT_SECONDS
    if not isinstance(error, APIError) or error.code not in _TEMPORARY_STATUS:
        return None
    wait = _suggested_delay(error)
    return wait if wait <= _MAX_WAIT_SECONDS else None


def _suggested_delay(error: APIError) -> float:
    """The delay in Google's RetryInfo detail, e.g. ``"retryDelay": "32s"``."""
    match = re.search(r"retryDelay\W+(\d+(?:\.\d+)?)s", str(error.details))
    return float(match.group(1)) if match else _DEFAULT_WAIT_SECONDS


def _describe(error: Exception) -> str:
    """What went wrong, without quoting the model's answer or the prompt."""
    if isinstance(error, APIError):
        return f"{error.code} {error.status}: {str(error.message)[:300]}"
    if isinstance(error, StructuredOutputError):
        cause = error.__cause__
        if isinstance(cause, ValidationError):
            problems = [f"{'.'.join(map(str, e['loc']))}: {e['type']}" for e in cause.errors(include_input=False)[:5]]
            return f"invalid output ({'; '.join(problems)})"
        return f"invalid output ({type(cause).__name__})" if cause else f"invalid output ({error})"
    return type(error).__name__
