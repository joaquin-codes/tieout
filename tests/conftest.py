from __future__ import annotations

import copy
from pathlib import Path

import pytest

from tieout.providers.base import ToolResult, ToolSpec, Usage

FIXTURES = Path(__file__).parent / "fixtures"
EXAMPLE_PDF = FIXTURES / "example-annual-report.pdf"


def _fv(label, page, cur, pri):
    return {"row_label": label, "page": page, "current": cur, "prior": pri}


# What a perfect model would return for the fictional Example Industries AG report.
EXAMPLE_ARGS = {
    "company": "Example Industries AG",
    "fiscal_year": "2025",
    "prior_year": "2024",
    "currency": "EUR",
    "unit": "millions",
    "notes": None,
    "figures": {
        "revenue": _fv("Revenue", 5, "1,284.6", "1,197.3"),
        "cost_of_sales": _fv("Cost of sales", 5, "(842.1)", "(801.9)"),
        "gross_profit": _fv("Gross profit", 5, "442.5", "395.4"),
        "ebit": _fv("Operating result (EBIT)", 5, "195.4", "160.3"),
        "profit_before_tax": _fv("Profit before tax", 5, "173.6", "140.7"),
        "income_tax": _fv("Income taxes", 5, "(41.7)", "(33.1)"),
        "net_profit": _fv("Profit after tax", 5, "131.9", "107.6"),
        "net_profit_parent": _fv("thereof attributable to shareholders of the parent", 5, "127.2", "104.1"),
        "total_assets": _fv("Total assets", 6, "1,753.5", "1,642.1"),
        "total_equity": _fv("Total equity", 7, "812.6", "739.4"),
        "non_current_liabilities": _fv("Non-current liabilities", 7, "563.2", "571.9"),
        "current_liabilities": _fv("Current liabilities", 7, "377.7", "330.8"),
        "cash": _fv("Cash and cash equivalents", 6, "164.9", "131.2"),
        "operating_cash_flow": _fv("Cash flow from operating activities", 8, "178.8", "160.5"),
        "capex": _fv("Payments for property, plant and equipment", 8, "(102.6)", "(94.3)"),
    },
}


class ScriptedProvider:
    """Returns pre-written tool calls in order, and remembers what it was asked."""

    name = "scripted"
    model = "scripted-1"

    def __init__(self, *responses: dict):
        self.responses = [copy.deepcopy(r) for r in responses]
        self.calls: list[dict] = []

    def call_tool(self, *, system: str, user: str, tool: ToolSpec, cache_key: str | None = None) -> ToolResult:
        self.calls.append({"system": system, "user": user, "tool": tool, "cache_key": cache_key})
        args = self.responses[min(len(self.calls) - 1, len(self.responses) - 1)]
        return ToolResult(args=args, provider=self.name, model=self.model, usage=Usage(1000, 200), latency_s=0.5)


@pytest.fixture
def example_args():
    return copy.deepcopy(EXAMPLE_ARGS)


@pytest.fixture(scope="session")
def example_doc():
    from tieout.pdf import load_pdf

    return load_pdf(EXAMPLE_PDF)
