"""Strict I-JSON (RFC 7493) parser and RFC 8785 JCS canonical serializer.

Pure Python stdlib implementation inspired by KonkovDV/Mandat (strictjson.py, jcs.py)
and KonkovDV/Poruchenie (canonical.py):
- Rejects duplicate keys at any object nesting level (prevents signature vs parser split-brain).
- Rejects NaN, Infinity, -Infinity, and out-of-range integers outside IEEE 754 safe bounds.
- Rejects lone UTF-16 surrogates (U+D800..U+DFFF, invalid in UTF-8 / RFC 7493 section 2.1).
- Enforces iterative nesting depth (<= 64) and payload byte size (<= 8 MiB) limits.
- Produces exact RFC 8785 JSON Canonicalization Scheme (JCS) bytes sorted by UTF-16 code units.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

MAX_JSON_DEPTH = 64
MAX_JSON_BYTES = 8 * 1024 * 1024
MAX_SAFE_INTEGER = (1 << 53) - 1

_LONE_SURROGATE = re.compile("[\ud800-\udfff]")
_JCS_SPECIAL = re.compile(r'["\\\x00-\x1f\ud800-\udfff]')
_JCS_ESCAPES = {
    '"': '\\"',
    "\\": "\\\\",
    "\b": "\\b",
    "\t": "\\t",
    "\n": "\\n",
    "\f": "\\f",
    "\r": "\\r",
}


class StrictJsonError(ValueError):
    """Raised when input violates RFC 7493 (I-JSON) or RFC 8785 (JCS) constraints."""


def _reject_constant(token: str) -> Any:
    raise StrictJsonError(f"Non-finite JSON constant rejected (RFC 7493): {token!r}")


def _unique_object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if _LONE_SURROGATE.search(key):
            raise StrictJsonError("Lone UTF-16 surrogate in JSON object key (RFC 7493 section 2.1)")
        if key in out:
            raise StrictJsonError(f"Duplicate JSON object key rejected (RFC 7493): {key!r}")
        out[key] = value
    return out


def _validate_structure_iterative(root: Any, max_depth: int = MAX_JSON_DEPTH) -> None:
    stack: list[tuple[Any, int]] = [(root, 0)]
    while stack:
        node, depth = stack.pop()
        if depth > max_depth:
            raise StrictJsonError(f"JSON nesting depth exceeds limit {max_depth}")
        if isinstance(node, str):
            if _LONE_SURROGATE.search(node):
                raise StrictJsonError("Lone UTF-16 surrogate in JSON string (RFC 7493 section 2.1)")
        elif isinstance(node, bool) or node is None:
            continue
        elif isinstance(node, int):
            if abs(node) > MAX_SAFE_INTEGER:
                raise StrictJsonError(f"Integer {node} outside RFC 7493 safe range +/-{MAX_SAFE_INTEGER}")
        elif isinstance(node, float):
            if not math.isfinite(node):
                raise StrictJsonError(f"Non-finite float rejected (RFC 7493): {node!r}")
        elif isinstance(node, dict):
            next_depth = depth + 1
            for k, v in node.items():
                if not isinstance(k, str):
                    raise StrictJsonError(f"Non-string JSON object key: {type(k).__name__}")
                if _LONE_SURROGATE.search(k):
                    raise StrictJsonError("Lone UTF-16 surrogate in JSON object key")
                stack.append((v, next_depth))
        elif isinstance(node, list):
            next_depth = depth + 1
            for item in node:
                stack.append((item, next_depth))


def loads_strict(
    raw: str | bytes,
    *,
    max_bytes: int = MAX_JSON_BYTES,
    max_depth: int = MAX_JSON_DEPTH,
    exact_fractions: bool = False,
) -> Any:
    """Parse JSON strictly according to RFC 7493 (no duplicate keys, NaN/Inf, lone surrogates).

    With `exact_fractions` a number with a fraction or an exponent comes as the Decimal that is
    written, not as the nearest binary float: volumes and money are read this way.
    """
    if isinstance(raw, bytes):
        if len(raw) > max_bytes:
            raise StrictJsonError(f"JSON payload exceeds {max_bytes} byte limit")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise StrictJsonError(f"Invalid UTF-8 in JSON payload: {exc}") from exc
    else:
        if len(raw.encode("utf-8", errors="surrogatepass")) > max_bytes:
            raise StrictJsonError(f"JSON payload exceeds {max_bytes} byte limit")
        text = raw

    if _LONE_SURROGATE.search(text):
        raise StrictJsonError("Raw lone UTF-16 surrogate in JSON input")

    try:
        parsed = json.loads(
            text,
            object_pairs_hook=_unique_object_pairs,
            parse_constant=_reject_constant,
            parse_float=Decimal if exact_fractions else None,
        )
    except StrictJsonError:
        raise
    except (json.JSONDecodeError, RecursionError, ValueError) as exc:
        raise StrictJsonError(f"Malformed JSON input: {exc}") from exc

    _validate_structure_iterative(parsed, max_depth=max_depth)
    return parsed


def _utf16_sort_key(key: str) -> bytes:
    if _LONE_SURROGATE.search(key):
        raise StrictJsonError("Lone UTF-16 surrogate in object key")
    return key.encode("utf-16-be")


def _jcs_escape_string(text: str) -> str:
    if not _JCS_SPECIAL.search(text):
        return f'"{text}"'
    out = ['"']
    for ch in text:
        code = ord(ch)
        if 0xD800 <= code <= 0xDFFF:
            raise StrictJsonError("Lone UTF-16 surrogate in string (RFC 8785)")
        esc = _JCS_ESCAPES.get(ch)
        if esc is not None:
            out.append(esc)
        elif code < 0x20:
            out.append(f"\\u{code:04x}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def _jcs_number(value: int | float) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        if abs(value) > MAX_SAFE_INTEGER:
            raise StrictJsonError(f"Integer {value} outside RFC 8785 safe range")
        return str(value)
    if not math.isfinite(value):
        raise StrictJsonError(f"Non-finite float cannot be serialized in JCS: {value!r}")
    if value == 0.0:
        return "0"
    if value.is_integer() and abs(value) <= MAX_SAFE_INTEGER:
        return str(int(value))
    # Python 3.11+ repr uses David Gay's shortest round-trip IEEE 754 representation
    text = repr(value)
    if "e" in text:
        mantissa, exp_str = text.split("e", 1)
        exp = int(exp_str)
        sign = "+" if exp >= 0 else "-"
        return f"{mantissa}e{sign}{abs(exp)}"
    return text


def canonical_jcs(obj: Any, *, max_depth: int = MAX_JSON_DEPTH) -> str:
    """Serialize a JSON-compatible object into deterministic RFC 8785 (JCS) string."""

    def _emit(node: Any, depth: int) -> str:
        if depth > max_depth:
            raise StrictJsonError(f"Object nesting depth exceeds {max_depth}")
        if node is None:
            return "null"
        if isinstance(node, bool):
            return "true" if node else "false"
        if isinstance(node, (int, float)):
            return _jcs_number(node)
        if isinstance(node, str):
            return _jcs_escape_string(node)
        if isinstance(node, Mapping):
            items: list[tuple[bytes, str, Any]] = []
            for k, v in node.items():
                if not isinstance(k, str):
                    raise StrictJsonError(f"JCS object key must be str, got {type(k).__name__}")
                items.append((_utf16_sort_key(k), k, v))
            items.sort(key=lambda t: t[0])
            parts = [f"{_jcs_escape_string(k)}:{_emit(v, depth + 1)}" for _, k, v in items]
            return "{" + ",".join(parts) + "}"
        if isinstance(node, Sequence) and not isinstance(node, (bytes, bytearray)):
            return "[" + ",".join(_emit(item, depth + 1) for item in node) + "]"
        raise StrictJsonError(f"Unsupported type for RFC 8785 JCS serialization: {type(node).__name__}")

    return _emit(obj, 0)


def canonical_jcs_bytes(obj: Any) -> bytes:
    """Serialize a JSON-compatible object into UTF-8 RFC 8785 JCS bytes."""
    return canonical_jcs(obj).encode("utf-8")
