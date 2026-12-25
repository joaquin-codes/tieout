"""The pipeline: locate -> extract (tool call) -> tie out -> repair once if needed."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError

from tieout import __version__
from tieout.checks import Check, Figure, build_figures, issues_for_repair, run_checks
from tieout.locate import Location, locate, selected_pages
from tieout.numbers import detect_decimal
from tieout.pdf import Document
from tieout.prompts import PROMPT_VERSION, SYSTEM, build_repair, build_user
from tieout.providers.base import Provider, ToolSpec, Usage
from tieout.schema import (
    FIELD_BY_KEY,
    TOOL_DESCRIPTION,
    TOOL_NAME,
    UNIT_TO_MILLIONS,
    Extraction,
    tool_parameters,
)

TOOL = ToolSpec(
    name=TOOL_NAME,
    description=TOOL_DESCRIPTION,
    parameters_openapi=tool_parameters("openapi"),
    parameters_jsonschema=tool_parameters("jsonschema"),
)


@dataclass
class Attempt:
    number: int
    issues: list[str]
    input_tokens: int
    output_tokens: int
    latency_s: float
    accepted: bool = False


@dataclass
class RunResult:
    source: dict[str, Any]
    provider: str
    model: str
    model_version: str
    locations: list[dict[str, Any]]
    pages_sent: list[int]
    decimal: str
    extraction: dict[str, Any] | None
    figures: list[dict[str, Any]]
    checks: list[dict[str, Any]]
    attempts: list[dict[str, Any]]
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))
    tieout_version: str = __version__
    prompt_version: str = PROMPT_VERSION

    # Convenience views ---------------------------------------------------------------
    @property
    def ok(self) -> bool:
        return self.extraction is not None and not any(c["status"] == "fail" for c in self.checks)

    @property
    def unit(self) -> str:
        return (self.extraction or {}).get("unit", "millions")

    @property
    def company(self) -> str:
        return (self.extraction or {}).get("company") or self.source.get("name", "Unknown")

    @property
    def usage(self) -> Usage:
        return Usage(sum(a["input_tokens"] for a in self.attempts), sum(a["output_tokens"] for a in self.attempts))

    @property
    def latency_s(self) -> float:
        return sum(a["latency_s"] for a in self.attempts)

    def figure(self, key: str, period: str) -> dict[str, Any] | None:
        return next((f for f in self.figures if f["field"] == key and f["period"] == period), None)

    def value_m(self, key: str, period: str) -> float | None:
        f = self.figure(key, period)
        if not f or f["value"] is None:
            return None
        return f["value"] * UNIT_TO_MILLIONS[self.unit]

    def check_status(self, key: str) -> str:
        """Worst status of any hard check that involves this field."""
        statuses = [c["status"] for c in self.checks if key in c.get("fields", []) and c.get("severity") == "hard"]
        if "fail" in statuses:
            return "fail"
        return "pass" if "pass" in statuses else "none"

    def to_dict(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RunResult:
        return cls(**{k: data[k] for k in cls.__dataclass_fields__ if k in data})


def _evaluate(args: dict[str, Any], doc: Document, decimal: str):
    try:
        extraction = Extraction.model_validate(args)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first.get("loc", ()))
        return None, [], [], [f"The tool call did not match the schema at {where}: {first.get('msg')}"]
    figures = build_figures(extraction, doc, decimal)
    checks = run_checks(extraction, figures, doc)
    return extraction, figures, checks, issues_for_repair(figures, checks)


def run_pipeline(
    doc: Document,
    provider: Provider,
    *,
    repair: bool = True,
    locations: list[Location] | None = None,
) -> RunResult:
    locations = locations or locate(doc)
    numbers = selected_pages(locations)
    pages = [p for p in (doc.page(n) for n in numbers) if p is not None]
    decimal = detect_decimal("\n".join(p.text for p in pages))
    user = build_user(doc.name, locations, pages)
    base_key = f"{doc.sha256}|{PROMPT_VERSION}"

    attempts: list[Attempt] = []
    first = provider.call_tool(system=SYSTEM, user=user, tool=TOOL, cache_key=f"{base_key}|attempt1")
    best = _evaluate(first.args, doc, decimal)
    best_result = first
    attempts.append(Attempt(1, best[3], first.usage.input_tokens, first.usage.output_tokens, first.latency_s))
    accepted = 0

    if repair and best[3]:
        second = provider.call_tool(
            system=SYSTEM, user=build_repair(user, first.args, best[3]), tool=TOOL, cache_key=f"{base_key}|attempt2"
        )
        retry = _evaluate(second.args, doc, decimal)
        attempts.append(Attempt(2, retry[3], second.usage.input_tokens, second.usage.output_tokens, second.latency_s))
        if retry[0] is not None and (best[0] is None or len(retry[3]) < len(best[3])):
            best, best_result, accepted = retry, second, 1
    attempts[accepted].accepted = True

    extraction, figures, checks, _ = best
    return RunResult(
        source={"name": doc.name, "sha256": doc.sha256, "total_pages": doc.total_pages},
        provider=provider.name,
        model=provider.model,
        model_version=best_result.model,
        locations=[loc.to_dict() for loc in locations],
        pages_sent=numbers,
        decimal=decimal,
        extraction=extraction.model_dump() if extraction else None,
        figures=[f.to_dict() for f in figures],
        checks=[c.to_dict() for c in checks],
        attempts=[a.__dict__ for a in attempts],
    )


def figures_from_run(run: RunResult) -> list[Figure]:
    return [Figure(**f) for f in run.figures]


def checks_from_run(run: RunResult) -> list[Check]:
    return [Check(**c) for c in run.checks]


def field_label(key: str) -> str:
    return FIELD_BY_KEY[key].label
