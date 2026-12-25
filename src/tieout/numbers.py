"""Turning printed figures into numbers, deterministically.

Annual reports print the same value many ways: ``4,566.4`` (English), ``4.566,4`` (German),
``(12.3)`` or ``-12.3`` or ``–12.3`` for negatives, and a lone dash for zero.
"""

from __future__ import annotations

import re

_MINUS_CHARS = "-\u2212\u2013\u2014\u2012"  # hyphen, minus, en dash, em dash, figure dash
_DASH_ONLY = re.compile(rf"^[{_MINUS_CHARS}]+$")
_EN_PATTERN = re.compile(r"\b\d{1,3}(?:,\d{3})+(?:\.\d+)?\b|\b\d+\.\d{1,2}\b")
_DE_PATTERN = re.compile(r"\b\d{1,3}(?:\.\d{3})+(?:,\d+)?\b|\b\d+,\d{1,2}\b")
_WS = re.compile(r"\s+")


def detect_decimal(text: str) -> str:
    """Guess the decimal separator of a document from how its numbers look."""
    en = len(_EN_PATTERN.findall(text))
    de = len(_DE_PATTERN.findall(text))
    return "," if de > en else "."


def parse_printed(printed: str | None, decimal: str = ".") -> float | None:
    """Parse a figure exactly as printed. Returns None when there is no figure."""
    if printed is None:
        return None
    s = str(printed).strip()
    if not s or s.lower() in {"n/a", "na", "n.a.", "null", "none"}:
        return None
    s = _WS.sub("", s)
    if _DASH_ONLY.match(s):
        return 0.0

    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative, s = True, s[1:-1]
    if s and s[0] in _MINUS_CHARS:
        negative, s = True, s[1:]
    if s.startswith("+"):
        s = s[1:]
    s = re.sub(r"[^\d.,]", "", s)
    if not s:
        return None

    s = s.replace(".", "").replace(",", ".") if decimal == "," else s.replace(",", "")
    try:
        value = float(s)
    except ValueError:
        return None
    return -value if negative else value


def decimals_in(printed: str | None, decimal: str = ".") -> int:
    """How many decimal places a printed figure shows (used for rounding tolerances)."""
    if not printed:
        return 0
    s = _WS.sub("", str(printed)).strip("()")
    if decimal not in s:
        return 0
    tail = s.rsplit(decimal, 1)[1]
    digits = re.match(r"\d*", tail)
    return len(digits.group(0)) if digits else 0


def normalize_for_search(text: str) -> str:
    """Collapse whitespace and unify minus signs so printed figures can be found in page text."""
    text = text.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-").replace("\u2012", "-")
    return _WS.sub("", text)


def appears_on_page(printed: str, page_text: str) -> bool:
    """True if the printed figure occurs on the page as a whole number (not inside a longer one).

    Sign style is ignored ("(41.7)" matches "-41.7"), and stray spaces inside a number that PDF
    text extraction sometimes adds ("1, 753.5") are tolerated.
    """
    needle = normalize_for_search(printed).strip("()").lstrip("-+")
    if not needle or not any(ch.isdigit() for ch in needle):
        return False
    body = r"\s?".join(re.escape(ch) for ch in needle)
    pattern = rf"(?<!\d)(?<!\d[.,]){body}(?!\d)(?![.,]\d)"
    return re.search(pattern, page_text) is not None
