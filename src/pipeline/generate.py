"""STAGE 1: Generate 6 candidate (demo_question, demo_sql, difficulty_llm) triples.

Uses `prompts/prompt_generate_examples_v1.txt` with `{{BASE_SCHEMA}}` and
`{{DOMAIN_GUARDRAILS}}` substituted in. Parses a JSON array from the response
robustly (prefers fenced ```json block, falls back to regex scan).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from src.llm import LLMResponse, chat_completion
from src.pipeline.hard_filter import Candidate
from src.utils.config import load_protocol, load_text
from src.utils.logging import get_logger

logger = get_logger(__name__)


@dataclass
class GenerateResult:
    candidates: list[Candidate]
    raw_response: LLMResponse
    parse_retried: bool = False
    parse_errors: list[str] = field(default_factory=list)


_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)
_ARRAY_RE = re.compile(r"\[[\s\S]*\]")


def _render_prompt(target_question: str, *, no_guardrails: bool = False) -> str:
    tmpl = load_text("prompts/prompt_generate_examples_v1.txt")
    base_schema = load_text("prompts/base_schema_v1.md")
    guardrails = "" if no_guardrails else load_text("prompts/domain_guardrails_v1.md")
    return (
        tmpl.replace("{{BASE_SCHEMA}}", base_schema)
        .replace("{{DOMAIN_GUARDRAILS}}", guardrails)
        .replace("{{TARGET_QUESTION}}", target_question.strip())
    )


def _parse_response(text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Extract 6-element JSON array robustly. Returns (items, error_notes)."""
    errors: list[str] = []
    # 1. Try fenced ```json block
    m = _FENCED_JSON_RE.search(text)
    if m:
        try:
            arr = json.loads(m.group(1).strip())
            if isinstance(arr, list):
                return arr, errors
            errors.append("fenced_block_not_list")
        except json.JSONDecodeError as e:
            errors.append(f"fenced_json_decode:{e}")
    # 2. Fallback: first `[ ... ]` substring
    m2 = _ARRAY_RE.search(text)
    if m2:
        try:
            arr = json.loads(m2.group(0))
            if isinstance(arr, list):
                return arr, errors
            errors.append("bracket_scan_not_list")
        except json.JSONDecodeError as e:
            errors.append(f"bracket_scan_decode:{e}")
    errors.append("no_json_array_found")
    return [], errors


def _items_to_candidates(items: list[dict[str, Any]]) -> list[Candidate]:
    out: list[Candidate] = []
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            continue
        q = it.get("demo_question") or it.get("question") or ""
        s = it.get("demo_sql") or it.get("sql") or ""
        d = it.get("difficulty_llm") or it.get("difficulty")
        if not q or not s:
            continue
        if isinstance(d, str):
            d_norm = d.strip().upper()
            if d_norm not in {"EASY", "NON_NESTED", "NESTED"}:
                d_norm = None
        else:
            d_norm = None
        out.append(
            Candidate(
                demo_question=str(q).strip(),
                demo_sql=str(s).strip().rstrip(";") + "",
                difficulty_llm=d_norm,
                meta={"gen_index": i},
            )
        )
    return out


def generate_candidates(target_question: str, *, retry_on_parse_fail: bool = True, no_guardrails: bool = False) -> GenerateResult:
    """Call the LLM to produce 6 demo candidates for the target question."""
    cfg = load_protocol()["sampling"]
    prompt = _render_prompt(target_question, no_guardrails=no_guardrails)
    messages = [{"role": "user", "content": prompt}]

    resp = chat_completion(
        messages=messages,
        temperature=float(cfg["temperature_generate"]),
        max_tokens=int(cfg["max_tokens_generate"]),
        seed=int(cfg["seed"]),
        top_p=float(cfg.get("top_p", 1.0)),
    )

    items, errs = _parse_response(resp.text)
    retried = False
    if not items and retry_on_parse_fail:
        logger.warning("generate_candidates: JSON parse failed (%s); retrying once", errs)
        retry_msg = messages + [
            {"role": "assistant", "content": resp.text},
            {
                "role": "user",
                "content": (
                    "Your previous response was not a valid JSON array. "
                    "Reply again with ONLY a single fenced ```json ... ``` block "
                    "containing an array of 6 objects in the format specified."
                ),
            },
        ]
        resp2 = chat_completion(
            messages=retry_msg,
            temperature=float(cfg["temperature_generate"]),
            max_tokens=int(cfg["max_tokens_generate"]),
            seed=int(cfg["seed"]),
            top_p=float(cfg.get("top_p", 1.0)),
        )
        items, errs2 = _parse_response(resp2.text)
        errs.extend(errs2)
        retried = True
        # Prefer final response for token accounting in caller
        resp = resp2

    cands = _items_to_candidates(items)
    return GenerateResult(candidates=cands, raw_response=resp, parse_retried=retried, parse_errors=errs)


__all__ = ["GenerateResult", "generate_candidates"]
