"""Finding the three primary statements inside a 300-page annual report.

A deterministic, explainable retrieval step: score every page for each statement, send only
the winners to the model. It cuts the prompt from ~300 pages to ~6, which makes runs cheap,
fast and easier to verify, and every choice comes with the reasons it was made.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from tieout.pdf import Document, Page
from tieout.schema import STATEMENT_LABELS

TITLES: dict[str, tuple[str, ...]] = {
    "income": (
        "consolidated income statement",
        "consolidated statement of income",
        "consolidated statement of profit or loss",
        "consolidated statement of profit and loss",
        "statement of profit or loss",
        "income statement",
    ),
    "balance": (
        "consolidated balance sheet",
        "consolidated statement of financial position",
        "statement of financial position",
        "balance sheet",
    ),
    "cashflow": (
        "consolidated cash flow statement",
        "consolidated statement of cash flows",
        "statement of cash flows",
        "cash flow statement",
    ),
}

ITEMS: dict[str, tuple[str, ...]] = {
    "income": (
        "revenue",
        "cost of sales",
        "gross profit",
        "operating",
        "before tax",
        "income tax",
        "after tax",
        "earnings per share",
        "attributable to",
        "financial result",
    ),
    "balance": (
        "total assets",
        "non-current assets",
        "current assets",
        "total equity",
        "non-current liabilities",
        "current liabilities",
        "equity and liabilities",
        "cash and cash equivalents",
        "inventories",
        "receivables",
    ),
    "cashflow": (
        "operating activities",
        "investing activities",
        "financing activities",
        "cash and cash equivalents at",
        "depreciation",
        "taxes paid",
        "property, plant and equipment",
        "dividends paid",
        "change in",
        "interest paid",
    ),
}

# Signals that a page talks *about* the statements rather than being one.
NEGATIVE: tuple[tuple[str, float], ...] = (
    ("condensed", 3.5),  # summary versions in the management report
    ("table of contents", 3.0),
    ("contents", 1.0),
    ("key figures", 1.5),
    ("five-year", 1.5),
    ("multi-year", 1.5),
    ("in accordance with ias", 0.6),
    ("accounting policies", 1.5),
    ("auditor", 1.0),
    ("audit opinion", 2.0),
    ("segment", 0.8),
    ("quarter", 0.8),
)

# Statements that often sit right after a primary statement but are not part of it.
NOT_A_CONTINUATION: tuple[str, ...] = (
    "comprehensive income",
    "changes in equity",
    "notes to the",
)

_NUMBER = re.compile(r"\(?-?\d{1,3}(?:[.,]\d{3})*(?:[.,]\d+)?\)?")
_DOT_LEADERS = re.compile(r"\.{5,}")
_WS = re.compile(r"\s+")


@dataclass
class PageScore:
    page: int
    score: float
    reasons: list[str] = field(default_factory=list)
    hits: int = 0
    density: float = 0.0
    other_title_on_top: bool = False


@dataclass
class Location:
    statement: str
    pages: list[int]
    score: float
    reasons: list[str]
    runners_up: list[PageScore] = field(default_factory=list)

    @property
    def label(self) -> str:
        return STATEMENT_LABELS[self.statement]

    def to_dict(self) -> dict:
        return {
            "statement": self.statement,
            "pages": self.pages,
            "score": round(self.score, 3),
            "reasons": self.reasons,
            "runners_up": [{"page": r.page, "score": round(r.score, 3)} for r in self.runners_up],
        }


def _numeric_density(text: str) -> float:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return 0.0
    rich = sum(1 for ln in lines if len(_NUMBER.findall(ln)) >= 2)
    return rich / len(lines)


def score_page(page: Page, statement: str) -> PageScore:
    raw = page.text.lower()
    flat = _WS.sub(" ", raw)
    head = flat[:400]
    score, reasons = 0.0, []

    title = next((t for t in TITLES[statement] if t in head), None)
    if title:
        score += 4.0
        reasons.append(f'title "{title}" at top of page')
    else:
        title = next((t for t in TITLES[statement] if t in flat), None)
        if title:
            score += 1.5
            reasons.append(f'mentions "{title}"')

    hits = [item for item in ITEMS[statement] if item in flat]
    if hits:
        score += 4.0 * len(hits) / len(ITEMS[statement])
        reasons.append(f"{len(hits)}/{len(ITEMS[statement])} typical line items")

    density = _numeric_density(page.text)
    score += 2.5 * density
    if density > 0.3:
        reasons.append(f"{density:.0%} of lines are rows of figures")

    for phrase, weight in NEGATIVE:
        if phrase in flat:
            score -= weight
    if len(_DOT_LEADERS.findall(raw)) >= 3:
        score -= 3.0
    # Notes pages repeat line items in prose; long pages of text are rarely a statement.
    words = len(flat.split())
    if words > 900:
        score -= 1.5
    # Is this page visibly a *different* statement? Judged on its first lines only.
    first_lines = " ".join(ln.strip().lower() for ln in page.text.splitlines()[:8] if ln.strip())
    first_lines = _WS.sub(" ", first_lines)
    own_title = any(t in first_lines for t in TITLES[statement])
    other_title = any(t in first_lines for other, ts in TITLES.items() if other != statement for t in ts)
    different = any(t in first_lines for t in NOT_A_CONTINUATION) or (other_title and not own_title)
    return PageScore(page=page.number, score=score, reasons=reasons, hits=len(hits), density=density,
                     other_title_on_top=different)


def locate(doc: Document, max_pages_per_statement: int = 2) -> list[Location]:
    """Best page(s) for each primary statement, with the reasons for each pick."""
    locations: list[Location] = []
    for statement in TITLES:
        scored = sorted((score_page(p, statement) for p in doc.pages), key=lambda s: s.score, reverse=True)
        if not scored:
            locations.append(Location(statement, [], 0.0, ["document has no text"]))
            continue
        best = scored[0]
        pages = [best.page]
        # Statements often run onto a second page (assets, then equity and liabilities).
        if max_pages_per_statement > 1:
            follower = next((s for s in scored if s.page == best.page + 1), None)
            if follower and not follower.other_title_on_top and (
                follower.score >= 0.55 * best.score
                or (follower.hits >= 3 and follower.density >= 0.5)  # e.g. "Equity and liabilities" page
            ):
                pages.append(follower.page)
        locations.append(
            Location(
                statement=statement,
                pages=pages,
                score=best.score,
                reasons=best.reasons,
                runners_up=[s for s in scored[1:4] if s.page not in pages],
            )
        )
    return locations


def selected_pages(locations: list[Location]) -> list[int]:
    seen: list[int] = []
    for loc in locations:
        for p in loc.pages:
            if p not in seen:
                seen.append(p)
    return sorted(seen)
