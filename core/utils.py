"""
AI Documentary Studio — Shared Utilities

Centralises helpers previously copy-pasted across every agent:
  - JSON parsing with markdown-fence stripping
  - Slug generation
  - Duration formatting
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional



def parse_json(raw: str) -> list | dict:
    """
    Parse JSON from LLM output.

    Handles:
      - Plain JSON
      - ```json ... ``` fenced blocks
      - ``` ... ``` fenced blocks (no language tag)
      - Smart/curly quotes replacements
      - Trailing commas in arrays/objects
      - Control characters removal
      - Truncated JSON repair (closes brackets/braces automatically)
      - Leading/trailing whitespace
    """
    raw = raw.strip()

    # Strip markdown code fences
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw, re.IGNORECASE)
    if fence_match:
        raw = fence_match.group(1).strip()

    # Strip any remaining leading ``` lines
    raw = re.sub(r"^```\w*\n?", "", raw)
    raw = re.sub(r"```$", "", raw).strip()

    # Replace smart/curly quotes with standard ASCII ones
    raw = raw.translate(str.maketrans({
        "“": '"', "”": '"', "‘": "'", "’": "'",
        "\u201c": '"', "\u201d": '"', "\u2018": "'", "\u2019": "'"
    }))

    # Clean trailing commas in objects and arrays
    raw = re.sub(r',\s*([\]}])', r'\1', raw)

    # Clean control characters (except tabs and newlines)
    def _clean_control_chars(m):
        char = m.group(0)
        return char if char in "\t\n\r" else ""
    raw = re.sub(r'[\x00-\x1F\x7F-\x9F]', _clean_control_chars, raw)

    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        # Try to extract the first complete JSON object or array via depth-tracking
        extracted = extract_first_complete_json(raw)
        if extracted:
            try:
                return json.loads(extracted)
            except json.JSONDecodeError:
                pass

        # Try regex fallback as a last resort
        json_match = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", raw)
        if json_match:
            try:
                return json.loads(json_match.group(1))
            except json.JSONDecodeError:
                pass

        # Attempt to repair truncated JSON (if output was cut off)
        repaired = repair_truncated_json(raw)
        if repaired:
            try:
                return json.loads(repaired)
            except json.JSONDecodeError:
                pass

        raise ValueError(f"Could not parse JSON from LLM output: {e}\n\nRaw:\n{raw[:500]}")


def extract_first_complete_json(raw: str) -> str | None:
    """
    Finds and returns the first complete JSON object or array in the string
    by tracking bracket/brace depth.
    """
    stack = []
    in_string = False
    escape = False
    start_idx = -1

    for i, char in enumerate(raw):
        if char == '"' and not escape:
            in_string = not in_string
        elif char == '\\' and in_string:
            escape = not escape
            continue
        elif not in_string:
            if char in "{[":
                if start_idx == -1:
                    start_idx = i
                stack.append(char)
            elif char in "}]":
                if stack:
                    top = stack[-1]
                    if (char == '}' and top == '{') or (char == ']' and top == '['):
                        stack.pop()
                        if not stack and start_idx != -1:
                            return raw[start_idx:i+1]
        escape = False
    return None



def repair_truncated_json(raw: str) -> str | None:
    """Balance brackets and braces to repair truncated JSON strings."""
    stack = []
    in_string = False
    escape = False

    for char in raw:
        if char == '"' and not escape:
            in_string = not in_string
        elif char == '\\' and in_string:
            escape = not escape
            continue
        elif not in_string:
            if char in "{[":
                stack.append(char)
            elif char in "}]":
                if stack:
                    top = stack[-1]
                    if (char == '}' and top == '{') or (char == ']' and top == '['):
                        stack.pop()
        escape = False

    if not stack:
        return None

    repaired = raw
    if in_string:
        repaired += '"'

    # Close brackets/braces in reverse order
    for char in reversed(stack):
        if char == '{':
            repaired += '}'
        elif char == '[':
            repaired += ']'

    return repaired



def seconds_to_timestamp(seconds: int) -> str:
    """Convert integer seconds to HH:MM:SS or MM:SS."""
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def slugify(text: str) -> str:
    """Convert topic text to a filesystem-safe slug."""
    from slugify import slugify as _slugify  # python-slugify
    return _slugify(text, separator="_")


def ensure_dir(path: Path) -> Path:
    """Create directory if it doesn't exist, return it."""
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_llm(temperature: float = 0.7, max_tokens: Optional[int] = None) -> ChatOpenAI:
    """
    Initialize and return the ChatOpenAI client.
    Configures for Gemini API via OpenAI compatibility if GEMINI_API_KEY is present,
    otherwise falls back to default OpenAI.
    """
    import os
    from langchain_openai import ChatOpenAI

    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_base = os.getenv("GEMINI_API_BASE", "https://generativelanguage.googleapis.com/v1beta/openai/").strip()

    if gemini_key:
        model = os.getenv("LLM_MODEL", "gemini-3.1-flash-lite").strip()
        return ChatOpenAI(
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            openai_api_key=gemini_key,
            openai_api_base=gemini_base,
            model_kwargs={"response_format": {"type": "json_object"}},
        )
    else:
        openai_key = os.getenv("OPENAI_API_KEY", "").strip()
        model = os.getenv("LLM_MODEL", "gpt-4o").strip()
        return ChatOpenAI(
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            openai_api_key=openai_key,
            model_kwargs={"response_format": {"type": "json_object"}},
        )



def get_openai_client() -> OpenAI:
    """
    Initialize and return the OpenAI client (specifically for DALL-E image generation).
    Uses the real OPENAI_API_KEY if configured, otherwise falls back to Gemini compatible endpoint.
    """
    import os
    from openai import OpenAI

    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    if openai_key and not openai_key.startswith("sk-..."):
        return OpenAI(api_key=openai_key)

    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_base = os.getenv("GEMINI_API_BASE", "https://generativelanguage.googleapis.com/v1beta/openai/").strip()

    if gemini_key:
        return OpenAI(
            api_key=gemini_key,
            base_url=gemini_base,
        )
    return OpenAI(api_key=openai_key)


