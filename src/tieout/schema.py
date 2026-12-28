"""What we extract, and the tool schema the model fills in.

Design rule: the model copies, the code computes. The model returns every figure as the
exact string printed in the report ("4,566.4", "(12.3)") plus the page it sits on. Parsing,
scaling and arithmetic happen in Python, where they can be tested and checked.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

Statement = Literal["income", "balance", "cashflow"]
Unit = Literal["units", "thousands", "millions", "billions"]
Dialect = Literal["openapi", "jsonschema"]

UNIT_TO_MILLIONS: dict[str, float] = {"units": 1e-6, "thousands": 1e-3, "millions": 1.0, "billions": 1e3}
STATEMENT_LABELS: dict[str, str] = {
    "income": "Income statement",
    "balance": "Balance sheet",
    "cashflow": "Cash flow statement",
}


@dataclass(frozen=True)
class FieldSpec:
    key: str
    label: str
    statement: Statement
    definition: str
    core: bool = True  # expected in almost every IFRS report; optional lines are False


FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec("revenue", "Revenue", "income", "Revenue or sales for the year, the top line of the income statement."),
    FieldSpec(
        "cost_of_sales",
        "Cost of sales",
        "income",
        "Cost of sales or cost of goods sold. Null if the statement uses the nature-of-expense format "
        "and has no cost of sales line.",
        core=False,
    ),
    FieldSpec("gross_profit", "Gross profit", "income", "Gross profit, only if printed as its own line.", core=False),
    FieldSpec(
        "ebit",
        "Operating profit (EBIT)",
        "income",
        "Operating result, operating profit or EBIT (earnings before interest and taxes), as labelled in "
        "the income statement.",
    ),
    FieldSpec("profit_before_tax", "Profit before tax", "income", "Profit or earnings before income taxes (EBT)."),
    FieldSpec("income_tax", "Income tax", "income", "Income taxes for the year, as printed (usually negative)."),
    FieldSpec(
        "net_profit",
        "Profit after tax",
        "income",
        "Profit after tax for the year in total, including the share of non-controlling interests.",
    ),
    FieldSpec(
        "net_profit_parent",
        "Profit attributable to shareholders",
        "income",
        "The part of profit after tax attributable to shareholders or owners of the parent company.",
    ),
    FieldSpec("total_assets", "Total assets", "balance", "Total assets."),
    FieldSpec("total_equity", "Total equity", "balance", "Total equity including non-controlling interests."),
    FieldSpec(
        "non_current_liabilities",
        "Non-current liabilities",
        "balance",
        "The subtotal line for all non-current liabilities.",
    ),
    FieldSpec("current_liabilities", "Current liabilities", "balance", "The subtotal line for all current liabilities."),
    FieldSpec("cash", "Cash and cash equivalents", "balance", "Cash and cash equivalents on the balance sheet."),
    FieldSpec(
        "operating_cash_flow",
        "Cash flow from operating activities",
        "cashflow",
        "Net cash flow from (or used in) operating activities.",
    ),
    FieldSpec(
        "capex",
        "Capital expenditure",
        "cashflow",
        "Payments for (investments in) property, plant and equipment. If intangible assets share the same "
        "line, use that line; if they are separate lines, use the property, plant and equipment line only.",
    ),
)

FIELD_KEYS: tuple[str, ...] = tuple(f.key for f in FIELDS)
FIELD_BY_KEY: dict[str, FieldSpec] = {f.key: f for f in FIELDS}
PERIODS: tuple[str, str] = ("current", "prior")

TOOL_NAME = "record_financials"
TOOL_DESCRIPTION = (
    "Record figures copied verbatim from the primary consolidated financial statements "
    "(income statement, balance sheet, cash flow statement). Call exactly once."
)

_UNIT_ALIASES = {
    "unit": "units",
    "units": "units",
    "eur": "units",
    "thousand": "thousands",
    "thousands": "thousands",
    "teur": "thousands",
    "k": "thousands",
    "eurk": "thousands",
    "eur thousand": "thousands",
    "million": "millions",
    "millions": "millions",
    "mio": "millions",
    "m": "millions",
    "mn": "millions",
    "eurm": "millions",
    "eur million": "millions",
    "billion": "billions",
    "billions": "billions",
    "bn": "billions",
}


class FieldValue(BaseModel):
    row_label: str | None = None
    page: int | None = None
    current: str | None = None
    prior: str | None = None

    @field_validator("row_label", "current", "prior", mode="before")
    @classmethod
    def _blank_to_none(cls, v: Any) -> Any:
        if v is None:
            return None
        v = str(v).strip()
        return v or None

    @field_validator("page", mode="before")
    @classmethod
    def _page(cls, v: Any) -> Any:
        if v in (None, "", "null"):
            return None
        return int(float(v))


class Extraction(BaseModel):
    company: str
    fiscal_year: str
    prior_year: str | None = None
    currency: str = "EUR"
    unit: Unit
    figures: dict[str, FieldValue] = Field(default_factory=dict)
    notes: str | None = None

    @field_validator("fiscal_year", "prior_year", mode="before")
    @classmethod
    def _year(cls, v: Any) -> Any:
        """'Jan-Dec 2025' -> '2025'; '20241' (2024 with a footnote mark) -> '2024'; '2025/26' kept."""
        if v is None:
            return None
        text = str(v).strip()
        match = re.search(r"(?<!\d)((?:19|20)\d\d(?:/\d\d)?)", text)
        return match.group(1) if match else text

    @field_validator("unit", mode="before")
    @classmethod
    def _unit(cls, v: Any) -> Any:
        key = str(v or "").strip().lower().replace("€", "eur").replace(".", "")
        return _UNIT_ALIASES.get(key, key)

    @field_validator("currency", mode="before")
    @classmethod
    def _currency(cls, v: Any) -> Any:
        v = str(v or "EUR").strip().upper()
        return {"€": "EUR", "$": "USD", "£": "GBP"}.get(v, v)

    @field_validator("figures", mode="before")
    @classmethod
    def _figures(cls, v: Any) -> Any:
        v = dict(v or {})
        return {k: (v.get(k) or {}) for k in FIELD_KEYS}


def _nullable(kind: str, dialect: Dialect, description: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = (
        {"type": kind, "nullable": True} if dialect == "openapi" else {"type": [kind, "null"]}
    )
    if description:
        out["description"] = description
    return out


def tool_parameters(dialect: Dialect) -> dict[str, Any]:
    """The tool's argument schema.

    Two dialects because providers differ: Gemini takes an OpenAPI 3.0 subset (``nullable``),
    Anthropic takes JSON Schema (``type: [..., "null"]``). Same shape either way.
    """

    def field_schema(spec: FieldSpec) -> dict[str, Any]:
        return {
            "type": "object",
            "description": spec.definition,
            "properties": {
                "row_label": _nullable("string", dialect, "The row label exactly as printed."),
                "page": _nullable("integer", dialect, "The page number from the === PAGE n === marker."),
                "current": _nullable(
                    "string", dialect, "Current-year figure exactly as printed, e.g. '4,566.4' or '(12.3)'."
                ),
                "prior": _nullable("string", dialect, "Prior-year figure exactly as printed."),
            },
            "required": ["row_label", "page", "current", "prior"],
        }

    return {
        "type": "object",
        "properties": {
            "company": {"type": "string", "description": "Group name as printed in the report."},
            "fiscal_year": {"type": "string", "description": "Current fiscal year as labelled, e.g. '2025'."},
            "prior_year": _nullable("string", dialect, "Prior fiscal year as labelled, e.g. '2024'."),
            "currency": {"type": "string", "description": "ISO currency code of the statements, e.g. 'EUR'."},
            "unit": {
                "type": "string",
                "enum": list(UNIT_TO_MILLIONS),
                "description": "Unit stated in the statement headers ('in EURm' is millions, 'TEUR' is thousands).",
            },
            "figures": {
                "type": "object",
                "properties": {spec.key: field_schema(spec) for spec in FIELDS},
                "required": list(FIELD_KEYS),
            },
            "notes": _nullable("string", dialect, "Anything ambiguous a reviewer should know. Keep it short."),
        },
        "required": ["company", "fiscal_year", "prior_year", "currency", "unit", "figures", "notes"],
    }
