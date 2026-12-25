"""The tie-out: deterministic checks that catch a model's mistakes before a human sees them.

1. Grounding: every figure must literally appear on the page the model cites.
2. Accounting identities: assets = equity + liabilities, profit before tax + tax = profit after
   tax, revenue - cost of sales = gross profit. Rounded figures are allowed a small tolerance.
3. Sanity: units match the statement headers, core lines are present, year-on-year moves are
   plausible.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from tieout.numbers import appears_on_page, decimals_in, parse_printed
from tieout.pdf import Document
from tieout.schema import FIELD_BY_KEY, FIELDS, PERIODS, UNIT_TO_MILLIONS, Extraction


@dataclass
class Figure:
    field: str
    period: str
    printed: str | None
    value: float | None  # in the report's own unit, sign as printed
    page: int | None
    row_label: str | None
    grounded: bool | None  # None when there is nothing to ground
    decimals: int = 0

    @property
    def label(self) -> str:
        return FIELD_BY_KEY[self.field].label

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Check:
    id: str
    name: str
    status: str  # pass | fail | warn | skip
    detail: str
    fields: list[str] = field(default_factory=list)
    severity: str = "hard"  # hard failures trigger a repair round

    def to_dict(self) -> dict:
        return asdict(self)


def build_figures(extraction: Extraction, doc: Document, decimal: str) -> list[Figure]:
    figures: list[Figure] = []
    for spec in FIELDS:
        fv = extraction.figures.get(spec.key)
        for period in PERIODS:
            printed = getattr(fv, period) if fv else None
            value = parse_printed(printed, decimal)
            page = fv.page if fv else None
            grounded: bool | None = None
            if printed is not None and value is not None:
                page_obj = doc.page(page) if page is not None else None
                grounded = bool(page_obj and appears_on_page(printed, page_obj.text))
            figures.append(
                Figure(
                    field=spec.key,
                    period=period,
                    printed=printed,
                    value=value,
                    page=page,
                    row_label=fv.row_label if fv else None,
                    grounded=grounded,
                    decimals=decimals_in(printed, decimal),
                )
            )
    return figures


def _index(figures: list[Figure]) -> dict[tuple[str, str], Figure]:
    return {(f.field, f.period): f for f in figures}


def _tolerance(*figs: Figure) -> float:
    biggest = max(abs(f.value or 0.0) for f in figs)
    step = 10.0 ** -max(f.decimals for f in figs)
    return max(0.0015 * biggest, 2 * step)


def _fmt(x: float) -> str:
    return f"{x:,.1f}" if abs(x) < 1e7 else f"{x:,.0f}"


def _identity(
    figures: dict[tuple[str, str], Figure],
    check_id: str,
    name: str,
    lhs: str,
    rhs: list[str],
    allow_signs: bool,
) -> list[Check]:
    """lhs == sum(rhs), checked per period. With allow_signs, rhs terms may be printed either sign."""
    out: list[Check] = []
    for period in PERIODS:
        figs = [figures.get((k, period)) for k in [lhs, *rhs]]
        if any(f is None or f.value is None for f in figs):
            missing = [k for k, f in zip([lhs, *rhs], figs, strict=True) if f is None or f.value is None]
            out.append(Check(f"{check_id}_{period}", f"{name} ({period} year)", "skip",
                             f"Not enough lines to check (missing: {', '.join(missing)}).", [lhs, *rhs]))
            continue
        lhs_v = figs[0].value  # type: ignore[union-attr]
        terms = [f.value for f in figs[1:]]  # type: ignore[union-attr]
        tol = _tolerance(*figs)  # type: ignore[arg-type]
        candidates = [sum(terms)]
        if allow_signs and len(terms) == 2:
            candidates.append(terms[0] - terms[1])
        diff = min(abs(lhs_v - c) for c in candidates)
        ok = diff <= tol
        detail = (
            f"{FIELD_BY_KEY[lhs].label} {_fmt(lhs_v)} vs "
            f"{' + '.join(_fmt(t) for t in terms)} = {_fmt(min(candidates, key=lambda c: abs(lhs_v - c)))}"
            f" (difference {_fmt(diff)}, tolerance {_fmt(tol)})"
        )
        out.append(Check(f"{check_id}_{period}", f"{name} ({period} year)", "pass" if ok else "fail",
                         detail, [lhs, *rhs]))
    return out


_UNIT_PATTERNS = {
    "thousands": re.compile(r"\bteur\b|\beur\s?k\b|€\s?k\b|\bthousand|\bin\s+teur|\bin\s+€?\s?000\b|\beur\s?'000", re.I),
    "millions": re.compile(r"\beur\s?m\b|\beurm\b|€\s?m\b|\bmillion|\bmio\b|\bin\s+eur\s?mn\b", re.I),
}


def check_unit(extraction: Extraction, doc: Document, figures: list[Figure]) -> Check:
    pages = sorted({f.page for f in figures if f.page is not None})
    text = "\n".join(doc.page(p).text for p in pages if doc.page(p))
    claimed = extraction.unit
    seen = [u for u, pat in _UNIT_PATTERNS.items() if pat.search(text)]
    if not text:
        return Check("unit", "Unit matches statement headers", "skip", "No cited pages to check.", severity="soft")
    if claimed in seen:
        return Check("unit", "Unit matches statement headers", "pass",
                     f"Statements say {claimed}; extraction says {claimed}.", severity="soft")
    if seen:
        return Check("unit", "Unit matches statement headers", "fail",
                     f"Statement headers mention {' and '.join(seen)}, but the extraction says {claimed}.")
    return Check("unit", "Unit matches statement headers", "warn",
                 f"Could not find a unit in the headers; extraction says {claimed}.", severity="soft")


def run_checks(extraction: Extraction, figures: list[Figure], doc: Document) -> list[Check]:
    idx = _index(figures)
    checks: list[Check] = []

    with_value = [f for f in figures if f.value is not None]
    ungrounded = [f for f in with_value if not f.grounded]
    if not with_value:
        checks.append(Check("grounding", "Every figure found on its cited page", "fail", "No figures extracted."))
    elif ungrounded:
        names = ", ".join(f"{f.label} {f.period} (p.{f.page})" for f in ungrounded[:6])
        checks.append(Check("grounding", "Every figure found on its cited page", "fail",
                            f"{len(with_value) - len(ungrounded)} of {len(with_value)} found. Not found: {names}.",
                            sorted({f.field for f in ungrounded})))
    else:
        checks.append(Check("grounding", "Every figure found on its cited page", "pass",
                            f"All {len(with_value)} figures appear on the page they cite."))

    checks += _identity(idx, "balance", "Assets = equity + liabilities", "total_assets",
                        ["total_equity", "non_current_liabilities", "current_liabilities"], allow_signs=False)
    checks += _identity(idx, "tax", "Profit before tax + tax = profit after tax", "net_profit",
                        ["profit_before_tax", "income_tax"], allow_signs=True)
    checks += _identity(idx, "gross", "Revenue - cost of sales = gross profit", "gross_profit",
                        ["revenue", "cost_of_sales"], allow_signs=True)

    for period in PERIODS:
        cash, assets = idx.get(("cash", period)), idx.get(("total_assets", period))
        if cash and assets and cash.value is not None and assets.value is not None:
            ok = 0 <= cash.value <= assets.value
            checks.append(Check(f"cash_{period}", f"Cash within total assets ({period} year)",
                                "pass" if ok else "fail",
                                f"Cash {_fmt(cash.value)} vs total assets {_fmt(assets.value)}.",
                                ["cash", "total_assets"]))

    checks.append(check_unit(extraction, doc, figures))

    missing = [s.label for s in FIELDS if s.core and idx[(s.key, "current")].value is None]
    checks.append(Check("coverage", "Core lines present", "pass" if not missing else "warn",
                        "All core lines extracted." if not missing else f"Missing: {', '.join(missing)}.",
                        severity="soft"))

    rev_c, rev_p = idx[("revenue", "current")], idx[("revenue", "prior")]
    if rev_c.value and rev_p.value:
        ratio = rev_c.value / rev_p.value
        ok = 0.33 <= ratio <= 3.0
        checks.append(Check("yoy", "Plausible year-on-year revenue change", "pass" if ok else "warn",
                            f"Revenue changed {ratio - 1:+.1%} year on year.", ["revenue"], severity="soft"))
    return checks


def issues_for_repair(figures: list[Figure], checks: list[Check]) -> list[str]:
    issues: list[str] = []
    for f in figures:
        if f.value is not None and not f.grounded:
            where = f"page {f.page}" if f.page is not None else "no page given"
            issues.append(f"{f.field} ({f.period} year): '{f.printed}' was not found on {where}.")
    for c in checks:
        if c.status == "fail" and c.severity == "hard" and c.id != "grounding":
            issues.append(f"{c.name}: {c.detail}")
    return issues


def value_in_millions(figure: Figure, unit: str) -> float | None:
    return None if figure.value is None else figure.value * UNIT_TO_MILLIONS[unit]
