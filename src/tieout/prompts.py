"""Prompts. Short, strict, and versioned: changing them means bumping PROMPT_VERSION."""

from __future__ import annotations

import json
from typing import Any

from tieout.locate import Location
from tieout.pdf import Page
from tieout.schema import FIELDS, STATEMENT_LABELS, TOOL_NAME

PROMPT_VERSION = "v1"

_FIELD_LINES = "\n".join(f"- {f.key} ({STATEMENT_LABELS[f.statement]}): {f.definition}" for f in FIELDS)

SYSTEM = f"""You are a meticulous financial analyst. You extract figures from the primary consolidated \
financial statements of a company's annual report. You receive the text of selected pages, each \
starting with a marker like === PAGE 142 ===. Record what you find by calling {TOOL_NAME} exactly once.

Rules:
1. Use only the primary consolidated statements: income statement, balance sheet (statement of \
financial position) and cash flow statement. Ignore key-figure overviews, segment tables, notes and \
the parent company's own single-entity statements.
2. Copy the row label and both figures (current year and prior year) exactly as printed, including \
thousands separators, decimals, minus signs and parentheses. Never convert, round, re-sign or \
calculate anything.
3. page is the number in the marker of the page where that row is printed.
4. If a field is not printed as its own line, return null for that field. Never derive it from other lines.
5. unit and currency come from the statement headers, e.g. "in EURm" is millions and "EUR thousand" \
or "TEUR" is thousands.

Fields:
{_FIELD_LINES}"""


def build_user(doc_name: str, locations: list[Location], pages: list[Page]) -> str:
    found = "\n".join(
        f"- {loc.label}: page {', '.join(map(str, loc.pages)) if loc.pages else 'not found'}" for loc in locations
    )
    body = "\n\n".join(f"=== PAGE {p.number} ===\n{p.text.strip()}" for p in pages)
    return (
        f"Report: {doc_name}\n"
        f"An automatic locator picked these pages as the primary statements:\n{found}\n"
        "If a statement is not on these pages, return null for its fields.\n\n"
        f"{body}"
    )


def build_repair(original_user: str, previous_args: dict[str, Any], issues: list[str]) -> str:
    listed = "\n".join(f"- {issue}" for issue in issues)
    return (
        f"{original_user}\n\n"
        "=== REVIEW OF YOUR PREVIOUS ANSWER ===\n"
        "Your previous call is below. An automatic tie-out found these problems:\n"
        f"{listed}\n\n"
        "Look at the pages again. Each figure must be copied exactly as printed and must appear on the page "
        "you cite. Totals must come from the printed subtotal lines. Call the tool again with the complete, "
        "corrected answer (all fields, not only the ones that changed).\n\n"
        f"Previous call:\n{json.dumps(previous_args, ensure_ascii=False)}"
    )
