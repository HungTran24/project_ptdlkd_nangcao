"""Groq LLM client wrapper with retries, rate-limit tracking, and budget cap.

All LLM calls in the pipeline go through :func:`chat_completion`. It returns a
:class:`LLMResponse` with text + usage + rate-limit headers so downstream code
can make routing / cost decisions.
"""

from __future__ import annotations

import os
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from tenacity import (
    RetryError,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from src.utils.config import load_protocol, project_root
from src.utils.logging import get_logger

logger = get_logger(__name__)

# Lazy import so that dependency errors are visible only at call site.
try:
    from groq import Groq  # type: ignore[import-not-found]
    from groq import APIError, APIStatusError, RateLimitError  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover
    Groq = None  # type: ignore[assignment]
    APIError = Exception  # type: ignore[assignment,misc]
    APIStatusError = Exception  # type: ignore[assignment,misc]
    RateLimitError = Exception  # type: ignore[assignment,misc]


# ---------------------------------------------------------------------------
# Budget tracker (process-wide)
# ---------------------------------------------------------------------------


@dataclass
class BudgetTracker:
    """Track cumulative USD spend + tokens across all calls in a process."""

    max_spend_usd: float
    spent_usd: float = 0.0
    total_in_tokens: int = 0
    total_out_tokens: int = 0
    calls: int = 0

    def charge(self, in_tokens: int, out_tokens: int, price_in: float, price_out: float) -> None:
        cost = in_tokens / 1_000_000 * price_in + out_tokens / 1_000_000 * price_out
        self.spent_usd += cost
        self.total_in_tokens += in_tokens
        self.total_out_tokens += out_tokens
        self.calls += 1
        if self.spent_usd > self.max_spend_usd:
            raise BudgetExceededError(
                f"Spend ${self.spent_usd:.4f} exceeded cap ${self.max_spend_usd:.2f}"
            )


class BudgetExceededError(RuntimeError):
    """Raised when the per-process spend cap is exceeded."""


_GLOBAL_BUDGET: BudgetTracker | None = None


def get_budget() -> BudgetTracker:
    """Return the process-wide budget tracker (lazy init from config)."""
    global _GLOBAL_BUDGET
    if _GLOBAL_BUDGET is None:
        cfg = load_protocol()
        cap = float(cfg["safeguards"]["max_spend_usd"])
        _GLOBAL_BUDGET = BudgetTracker(max_spend_usd=cap)
    return _GLOBAL_BUDGET


def reset_budget(cap_usd: float | None = None) -> BudgetTracker:
    """Reset the global tracker (used in tests / between runs)."""
    global _GLOBAL_BUDGET
    cfg = load_protocol()
    cap = float(cap_usd) if cap_usd is not None else float(cfg["safeguards"]["max_spend_usd"])
    _GLOBAL_BUDGET = BudgetTracker(max_spend_usd=cap)
    return _GLOBAL_BUDGET


# ---------------------------------------------------------------------------
# Rate-limit tracker (sleep when remaining < reserve_pct)
# ---------------------------------------------------------------------------


@dataclass
class RateLimitState:
    """Mirror of the last-seen `x-ratelimit-*` headers from Groq."""

    remaining_requests: float | None = None
    remaining_tokens: float | None = None
    limit_requests: float | None = None
    limit_tokens: float | None = None
    reset_requests_sec: float | None = None
    reset_tokens_sec: float | None = None

    @classmethod
    def from_headers(cls, headers: dict[str, Any]) -> "RateLimitState":
        return cls(
            remaining_requests=_safe_float(headers.get("x-ratelimit-remaining-requests")),
            remaining_tokens=_safe_float(headers.get("x-ratelimit-remaining-tokens")),
            limit_requests=_safe_float(headers.get("x-ratelimit-limit-requests")),
            limit_tokens=_safe_float(headers.get("x-ratelimit-limit-tokens")),
            reset_requests_sec=_parse_reset(headers.get("x-ratelimit-reset-requests")),
            reset_tokens_sec=_parse_reset(headers.get("x-ratelimit-reset-tokens")),
        )


def _safe_float(v: Any) -> float | None:
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _parse_reset(v: Any) -> float | None:
    """Groq returns reset values like `1m30s` or `2s`. Convert to seconds."""
    if v is None:
        return None
    s = str(v).strip()
    total = 0.0
    num = ""
    for ch in s:
        if ch.isdigit() or ch == ".":
            num += ch
        else:
            if not num:
                continue
            val = float(num)
            if ch == "m":
                total += val * 60.0
            elif ch == "s":
                total += val
            elif ch == "h":
                total += val * 3600.0
            num = ""
    if num:
        try:
            total += float(num)
        except ValueError:
            pass
    return total if total > 0 else None


_LAST_RATE_STATE: RateLimitState | None = None


def get_last_rate_state() -> RateLimitState | None:
    return _LAST_RATE_STATE


def _maybe_throttle(state: RateLimitState, reserve_pct: float) -> None:
    """Sleep until reset if we're under the reserve percentage."""
    if state.remaining_tokens is not None and state.limit_tokens:
        if state.remaining_tokens / state.limit_tokens < reserve_pct:
            sleep_for = state.reset_tokens_sec or 5.0
            logger.warning(
                "token budget low (%.0f/%.0f); sleeping %.1fs",
                state.remaining_tokens,
                state.limit_tokens,
                sleep_for,
            )
            time.sleep(min(sleep_for + 0.5, 120.0))
            return
    if state.remaining_requests is not None and state.limit_requests:
        if state.remaining_requests / state.limit_requests < reserve_pct:
            sleep_for = state.reset_requests_sec or 2.0
            logger.warning(
                "request budget low (%.0f/%.0f); sleeping %.1fs",
                state.remaining_requests,
                state.limit_requests,
                sleep_for,
            )
            time.sleep(min(sleep_for + 0.5, 120.0))


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------


@dataclass
class LLMResponse:
    text: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    model: str
    response_id: str | None
    system_fingerprint: str | None
    rate_state: RateLimitState | None
    raw: Any = field(default=None, repr=False)


_CLIENT: Any = None


def get_client() -> Any:
    """Create and cache a Groq client, loading `.env` if needed."""
    global _CLIENT
    if _CLIENT is not None:
        return _CLIENT
    if Groq is None:
        raise RuntimeError(
            "groq package is not installed. Run `pip install -r requirements.txt`."
        )
    load_dotenv(project_root() / ".env")
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY missing. Create `.env` from `.env.example`.")
    _CLIENT = Groq(api_key=api_key)
    return _CLIENT


def _resolve_model(override: str | None) -> str:
    if override:
        return override
    cfg = load_protocol()
    return str(cfg["model"]["name"])


def _resolve_prices() -> tuple[float, float]:
    cfg = load_protocol()["model"]
    return float(cfg["price_usd_per_m_in"]), float(cfg["price_usd_per_m_out"])


class TransientError(RuntimeError):
    """Errors we retry on: 429, 5xx, network."""


def _is_transient(exc: BaseException) -> bool:
    if isinstance(exc, TransientError):
        return True
    if isinstance(exc, RateLimitError):
        return True
    if isinstance(exc, APIStatusError):
        status = getattr(exc, "status_code", None)
        return status is not None and (status == 429 or 500 <= status < 600)
    if isinstance(exc, APIError):
        return True
    return False


@retry(
    retry=retry_if_exception_type((RateLimitError, APIError, APIStatusError, TransientError)),
    wait=wait_exponential_jitter(initial=2, max=60),
    stop=stop_after_attempt(5),
    reraise=True,
)
def _chat_with_retry(**kwargs: Any) -> Any:
    client = get_client()
    return client.chat.completions.with_raw_response.create(**kwargs)


def chat_completion(
    messages: list[dict[str, str]],
    *,
    temperature: float,
    max_tokens: int,
    model: str | None = None,
    seed: int | None = None,
    top_p: float | None = 1.0,
    response_format: dict[str, Any] | None = None,
) -> LLMResponse:
    """Call Groq chat completions with retry/backoff and budget tracking.

    Raises:
        BudgetExceededError: if spend cap is exceeded after accounting.
        RetryError / APIError: if all retries fail.
    """
    global _LAST_RATE_STATE

    cfg = load_protocol()
    resolved_model = _resolve_model(model)
    reserve_pct = float(cfg["safeguards"]["rate_limit_reserve_pct"])

    # Pre-throttle based on last known state.
    if _LAST_RATE_STATE is not None:
        _maybe_throttle(_LAST_RATE_STATE, reserve_pct)

    kwargs: dict[str, Any] = dict(
        model=resolved_model,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
        top_p=top_p,
    )
    if seed is not None:
        kwargs["seed"] = seed
    if response_format is not None:
        kwargs["response_format"] = response_format

    t0 = time.perf_counter()
    raw = _chat_with_retry(**kwargs)
    elapsed = time.perf_counter() - t0

    parsed = raw.parse()
    headers = {k.lower(): v for k, v in dict(raw.headers).items()} if hasattr(raw, "headers") else {}
    rate_state = RateLimitState.from_headers(headers)
    _LAST_RATE_STATE = rate_state

    choice = parsed.choices[0]
    text = choice.message.content or ""
    usage = parsed.usage
    in_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
    out_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
    total_tokens = int(getattr(usage, "total_tokens", in_tokens + out_tokens) or 0)

    price_in, price_out = _resolve_prices()
    get_budget().charge(in_tokens, out_tokens, price_in, price_out)

    logger.info(
        "chat %s | %.2fs | in=%d out=%d | rem_tok=%s rem_req=%s",
        resolved_model,
        elapsed,
        in_tokens,
        out_tokens,
        rate_state.remaining_tokens,
        rate_state.remaining_requests,
    )

    return LLMResponse(
        text=text,
        prompt_tokens=in_tokens,
        completion_tokens=out_tokens,
        total_tokens=total_tokens,
        model=resolved_model,
        response_id=getattr(parsed, "id", None),
        system_fingerprint=getattr(parsed, "system_fingerprint", None),
        rate_state=rate_state,
        raw=parsed,
    )


__all__ = [
    "BudgetExceededError",
    "BudgetTracker",
    "LLMResponse",
    "RateLimitState",
    "chat_completion",
    "get_budget",
    "get_client",
    "get_last_rate_state",
    "reset_budget",
]
