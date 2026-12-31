"""Parse pasted CSV or JSON into a validated watchlist name and symbol set.

Supports three convenient shapes:

* JSON object ``{"name": "...", "symbols": ["BTCUSDT", ...]}`` (or a
  comma-separated ``symbols`` string), or a bare JSON array of symbols.
* The CSV produced by ``GET /v1/watchlists/{id}/export`` (header
  ``watchlist_id,watchlist,symbol``), so an exported list can be round-tripped.
* Plain CSV lines of comma/semicolon/newline-separated symbols, with an
  optional ``name,<list name>`` header row or an explicit name parameter.
"""

from __future__ import annotations

import csv
import io
import json
import re

MAX_SYMBOLS = 50
MAX_NAME_LENGTH = 64
MAX_CONTENT_LENGTH = 10_000
SYMBOL_PATTERN = re.compile(r"^[A-Z0-9._-]{1,24}$")


def _clean_symbols(parts: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for part in parts:
        symbol = part.strip().upper()
        if not symbol:
            continue
        if not SYMBOL_PATTERN.match(symbol):
            raise ValueError(f"invalid symbol: {part.strip()}")
        if symbol not in seen:
            seen.add(symbol)
            out.append(symbol)
    if not out:
        raise ValueError("at least one symbol is required")
    if len(out) > MAX_SYMBOLS:
        raise ValueError(f"at most {MAX_SYMBOLS} distinct symbols are supported")
    return out


def _clean_name(value: str | None) -> str:
    name = (value or "").strip()
    if not name:
        raise ValueError("watchlist name must not be empty")
    if len(name) > MAX_NAME_LENGTH:
        raise ValueError(f"watchlist name must be at most {MAX_NAME_LENGTH} characters")
    return name


def _split_symbols(value: str) -> list[str]:
    return re.split(r"[,;\s]+", value)


def _parse_json(text: str, name: str | None) -> tuple[str, list[str]]:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        raise ValueError("invalid JSON content") from None
    if isinstance(payload, dict):
        list_name = name if name is not None else payload.get("name")
        raw = payload.get("symbols")
        if isinstance(raw, str):
            parts = _split_symbols(raw)
        elif isinstance(raw, list):
            parts = [str(item) for item in raw]
        else:
            # Input parsing reports every user-facing error as ValueError so the
            # HTTP layer maps all of them to a 400; a TypeError here would 500.
            raise ValueError("JSON object must contain a 'symbols' list or string")  # noqa: TRY004
    elif isinstance(payload, list):
        list_name = name
        parts = [str(item) for item in payload]
    else:
        # Same contract as above: all malformed-input errors are ValueError.
        raise ValueError("JSON content must be an object or an array of symbols")  # noqa: TRY004
    return _clean_name(list_name), _clean_symbols(parts)


def _parse_csv(text: str, name: str | None) -> tuple[str, list[str]]:
    rows = list(csv.reader(io.StringIO(text)))
    list_name = name
    parts: list[str] = []
    if rows:
        header = [cell.strip().lower() for cell in rows[0]]
        if "symbol" in header:
            sym_idx = header.index("symbol")
            if "watchlist" in header and list_name is None:
                wl_idx = header.index("watchlist")
                for row in rows[1:]:
                    if len(row) > wl_idx and row[wl_idx].strip():
                        list_name = row[wl_idx].strip()
                        break
            for row in rows[1:]:
                if len(row) > sym_idx and row[sym_idx].strip():
                    parts.append(row[sym_idx].strip())
            return _clean_name(list_name), _clean_symbols(parts)
    for row in rows:
        cells = [cell.strip() for cell in row if cell.strip()]
        if not cells:
            continue
        if cells[0].lower() == "name" and len(cells) >= 2 and list_name is None:
            list_name = cells[1]
            continue
        for cell in cells:
            parts.extend(_split_symbols(cell))
    return _clean_name(list_name), _clean_symbols(parts)


def parse(
    content: str, name: str | None = None, fmt: str = "auto"
) -> tuple[str, list[str]]:
    """Return ``(name, deduped symbols)`` from pasted CSV or JSON content."""
    if fmt not in ("auto", "csv", "json"):
        raise ValueError("format must be 'auto', 'csv', or 'json'")
    text = content.strip()
    if not text:
        raise ValueError("content must not be empty")
    if len(text) > MAX_CONTENT_LENGTH:
        raise ValueError(f"content must be at most {MAX_CONTENT_LENGTH} characters")
    if fmt == "auto":
        fmt = "json" if text[0] in "{[" else "csv"
    return _parse_json(text, name) if fmt == "json" else _parse_csv(text, name)
