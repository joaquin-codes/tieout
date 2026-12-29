"""The eval harness: run the pipeline on real reports and score it against hand-checked figures."""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from tieout.extract import RunResult, run_pipeline
from tieout.locate import Location, locate, selected_pages
from tieout.pdf import Document, load_page_cache, load_pdf, save_page_cache
from tieout.providers.base import Provider, ProviderError
from tieout.schema import FIELD_BY_KEY, FIELDS, PERIODS, UNIT_TO_MILLIONS


@dataclass
class FieldScore:
    field: str
    period: str
    gold: float | None
    predicted: float | None
    outcome: str  # correct | correct_null | wrong | missed | hallucinated
    printed: str | None = None
    page: int | None = None


@dataclass
class ReportScore:
    slug: str
    company: str
    fields: list[FieldScore] = field(default_factory=list)
    grounded: int = 0
    predicted: int = 0
    checks_passed: int = 0
    checks_total: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_s: float = 0.0
    attempts: int = 1
    repaired: bool = False

    @property
    def total(self) -> int:
        return len(self.fields)

    @property
    def correct(self) -> int:
        return sum(1 for f in self.fields if f.outcome in ("correct", "correct_null"))

    @property
    def accuracy(self) -> float:
        return self.correct / self.total if self.total else 0.0

    @property
    def value_accuracy(self) -> float:
        gold = [f for f in self.fields if f.gold is not None]
        return sum(1 for f in gold if f.outcome == "correct") / len(gold) if gold else 0.0

    @property
    def hallucinated(self) -> int:
        return sum(1 for f in self.fields if f.outcome == "hallucinated")

    @property
    def grounding_rate(self) -> float:
        return self.grounded / self.predicted if self.predicted else 0.0

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.update(total=self.total, correct=self.correct, accuracy=self.accuracy,
                 value_accuracy=self.value_accuracy, hallucinated=self.hallucinated,
                 grounding_rate=self.grounding_rate)
        return d


def load_manifest(path: str | Path) -> list[dict[str, Any]]:
    return yaml.safe_load(Path(path).read_text("utf-8"))["reports"]


def load_gold(path: str | Path) -> dict[str, Any] | None:
    p = Path(path)
    return json.loads(p.read_text("utf-8")) if p.exists() else None


def score(run: RunResult, gold: dict[str, Any], slug: str) -> ReportScore:
    gold_scale = UNIT_TO_MILLIONS[gold["unit"]]
    pred_scale = UNIT_TO_MILLIONS[run.unit] if run.extraction else 1.0
    rs = ReportScore(slug=slug, company=gold.get("company", run.company))
    for spec in FIELDS:
        g_field = gold["fields"].get(spec.key, {})
        for period in PERIODS:
            g = g_field.get(period)
            fig = run.figure(spec.key, period) or {}
            p = fig.get("value")
            g_m = None if g is None else g * gold_scale
            p_m = None if p is None else p * pred_scale
            if g_m is None and p_m is None:
                outcome = "correct_null"
            elif g_m is None:
                outcome = "hallucinated"
            elif p_m is None:
                outcome = "missed"
            else:
                # Exact match is the bar: a figure copied from the page is either right or wrong.
                outcome = "correct" if math.isclose(p_m, g_m, rel_tol=1e-9, abs_tol=1e-9) else "wrong"
            rs.fields.append(FieldScore(spec.key, period, g, p, outcome, fig.get("printed"), fig.get("page")))
    with_value = [f for f in run.figures if f["value"] is not None]
    rs.predicted = len(with_value)
    rs.grounded = sum(1 for f in with_value if f["grounded"])
    decided = [c for c in run.checks if c["status"] in ("pass", "fail")]
    rs.checks_total = len(decided)
    rs.checks_passed = sum(1 for c in decided if c["status"] == "pass")
    usage = run.usage
    rs.input_tokens, rs.output_tokens = usage.input_tokens, usage.output_tokens
    rs.latency_s = run.latency_s
    rs.attempts = len(run.attempts)
    rs.repaired = any(a["accepted"] and a["number"] == 2 for a in run.attempts)
    return rs


def _locations_from(data: list[dict[str, Any]]) -> list[Location]:
    return [Location(d["statement"], d["pages"], d["score"], d.get("reasons", [])) for d in data]


def prepare_document(entry: dict[str, Any], reports_dir: Path, cache_dir: Path, offline: bool):
    """Full PDF when we have it; otherwise the cached pages from the last real run."""
    cache_path = cache_dir / f"{entry['slug']}.json"
    if offline:
        doc = load_page_cache(cache_path)
        meta = json.loads(cache_path.read_text("utf-8"))
        return doc, _locations_from(meta["locations"])
    doc = load_pdf(reports_dir / entry["file"])
    locations = locate(doc)
    save_page_cache(doc, selected_pages(locations), cache_path)
    meta = json.loads(cache_path.read_text("utf-8"))
    meta["locations"] = [loc.to_dict() for loc in locations]
    cache_path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), "utf-8")
    return doc, locations


def run_eval(
    manifest: str | Path,
    provider: Provider,
    *,
    reports_dir: str | Path,
    cache_dir: str | Path,
    gold_dir: str | Path,
    out_dir: str | Path,
    offline: bool = False,
    only: list[str] | None = None,
    on_report=None,
) -> dict[str, Any]:
    from tieout.excel import write_workbook

    reports_dir, cache_dir, gold_dir, out_dir = map(Path, (reports_dir, cache_dir, gold_dir, out_dir))
    out_dir.mkdir(parents=True, exist_ok=True)
    scores: list[ReportScore] = []
    runs: list[RunResult] = []
    failures: list[dict[str, Any]] = []
    for entry in load_manifest(manifest):
        if only and entry["slug"] not in only:
            continue
        doc: Document
        doc, locations = prepare_document(entry, reports_dir, cache_dir, offline)
        try:
            run = run_pipeline(doc, provider, locations=locations)
        except ProviderError as exc:
            failures.append({"slug": entry["slug"], "company": entry.get("company"), "error": str(exc)[:500]})
            if on_report:
                on_report(entry, None, None, error=str(exc))
            continue
        runs.append(run)
        (out_dir / f"{entry['slug']}.json").write_text(json.dumps(run.to_dict(), indent=1, ensure_ascii=False), "utf-8")
        write_workbook(run, out_dir / f"{entry['slug']}.xlsx")
        gold = load_gold(gold_dir / f"{entry['slug']}.json")
        if gold:
            rs = score(run, gold, entry["slug"])
            scores.append(rs)
            if on_report:
                on_report(entry, run, rs)
        elif on_report:
            on_report(entry, run, None)

    summary = summarize(scores, provider)
    summary["failures"] = failures
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=1), "utf-8")
    (out_dir / "summary.md").write_text(summary_markdown(summary), "utf-8")
    if runs:
        from tieout.excel import write_comps

        write_comps(runs, out_dir / "peer-snapshot.xlsx")
    return summary


def summarize(scores: list[ReportScore], provider: Provider) -> dict[str, Any]:
    total = sum(s.total for s in scores)
    correct = sum(s.correct for s in scores)
    gold_values = sum(1 for s in scores for f in s.fields if f.gold is not None)
    correct_values = sum(1 for s in scores for f in s.fields if f.outcome == "correct")
    predicted = sum(s.predicted for s in scores)
    grounded = sum(s.grounded for s in scores)
    checks_total = sum(s.checks_total for s in scores)
    checks_passed = sum(s.checks_passed for s in scores)
    per_field: dict[str, dict[str, int]] = {}
    for s in scores:
        for f in s.fields:
            bucket = per_field.setdefault(f.field, {"correct": 0, "total": 0})
            bucket["total"] += 1
            bucket["correct"] += f.outcome in ("correct", "correct_null")
    return {
        "provider": provider.name,
        "model": provider.model,
        "reports": [s.to_dict() for s in scores],
        "totals": {
            "reports": len(scores),
            "fields": total,
            "correct": correct,
            "accuracy": correct / total if total else 0.0,
            "gold_values": gold_values,
            "correct_values": correct_values,
            "value_accuracy": correct_values / gold_values if gold_values else 0.0,
            "hallucinated": sum(s.hallucinated for s in scores),
            "grounding_rate": grounded / predicted if predicted else 0.0,
            "checks_passed": checks_passed,
            "checks_total": checks_total,
            "input_tokens": sum(s.input_tokens for s in scores),
            "output_tokens": sum(s.output_tokens for s in scores),
            "latency_s": sum(s.latency_s for s in scores),
            "repaired": sum(1 for s in scores if s.repaired),
        },
        "per_field": {k: {**v, "label": FIELD_BY_KEY[k].label} for k, v in per_field.items()},
    }


def summary_markdown(summary: dict[str, Any]) -> str:
    t = summary["totals"]
    lines = [
        f"# Eval results: {summary['provider']} / {summary['model']}",
        "",
        f"**{t['correct']}/{t['fields']} fields correct ({t['accuracy']:.1%})** across {t['reports']} annual reports. "
        f"{t['correct_values']}/{t['gold_values']} printed values exact, {t['hallucinated']} hallucinated, "
        f"{t['grounding_rate']:.1%} of figures found on their cited page, "
        f"{t['checks_passed']}/{t['checks_total']} tie-out checks passed.",
        "",
        "| Report | Accuracy | Exact values | Grounded | Checks | Attempts | Tokens in/out | Model time |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in summary["reports"]:
        gold_values = sum(1 for f in r["fields"] if f["gold"] is not None)
        exact = sum(1 for f in r["fields"] if f["outcome"] == "correct")
        lines.append(
            f"| {r['company']} | {r['accuracy']:.1%} | {exact}/{gold_values} | {r['grounding_rate']:.0%} | "
            f"{r['checks_passed']}/{r['checks_total']} | {r['attempts']} | "
            f"{r['input_tokens']:,}/{r['output_tokens']:,} | {r['latency_s']:.1f}s |"
        )
    misses = [(r["company"], f) for r in summary["reports"] for f in r["fields"]
              if f["outcome"] not in ("correct", "correct_null")]
    if misses:
        lines += ["", "## Misses", "", "| Report | Field | Period | Gold | Predicted | Outcome |", "|---|---|---|---|---|---|"]
        for company, f in misses:
            lines.append(f"| {company} | {FIELD_BY_KEY[f['field']].label} | {f['period']} | {f['gold']} | "
                         f"{f['predicted']} | {f['outcome']} |")
    return "\n".join(lines) + "\n"
