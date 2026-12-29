"""Export eval results as static JSON for the showcase site."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import yaml

from tieout.extract import RunResult
from tieout.schema import FIELDS, STATEMENT_LABELS


def build_site_data(results_dir: str | Path, cache_dir: str | Path, manifest: str | Path, web_dir: str | Path) -> Path:
    results_dir, cache_dir, web_dir = Path(results_dir), Path(cache_dir), Path(web_dir)
    data_dir, downloads = web_dir / "data", web_dir / "downloads"
    data_dir.mkdir(parents=True, exist_ok=True)
    downloads.mkdir(parents=True, exist_ok=True)

    entries = yaml.safe_load(Path(manifest).read_text("utf-8"))["reports"]
    summary = json.loads((results_dir / "summary.json").read_text("utf-8"))
    scores = {r["slug"]: r for r in summary["reports"]}
    index: list[dict[str, Any]] = []

    for entry in entries:
        slug = entry["slug"]
        run_path = results_dir / f"{slug}.json"
        if not run_path.exists():
            continue
        run = RunResult.from_dict(json.loads(run_path.read_text("utf-8")))
        cache = json.loads((cache_dir / f"{slug}.json").read_text("utf-8"))
        score = scores.get(slug)
        outcomes = {(f["field"], f["period"]): f for f in (score or {}).get("fields", [])}
        rows = []
        for spec in FIELDS:
            row = {"key": spec.key, "label": spec.label, "statement": spec.statement, "core": spec.core}
            for period in ("current", "prior"):
                fig = run.figure(spec.key, period) or {}
                out = outcomes.get((spec.key, period), {})
                row[period] = {
                    "printed": fig.get("printed"),
                    "value_m": run.value_m(spec.key, period),
                    "page": fig.get("page"),
                    "grounded": fig.get("grounded"),
                    "gold": out.get("gold"),
                    "outcome": out.get("outcome"),
                }
            row["row_label"] = next(
                (f["row_label"] for f in run.figures if f["field"] == spec.key and f["row_label"]), None
            )
            rows.append(row)
        detail = {
            "slug": slug,
            "company": entry.get("company") or run.company,
            "short": entry.get("short") or entry.get("company"),
            "sector": entry.get("sector"),
            "url": entry.get("url"),
            "file": run.source.get("name"),
            "total_pages": run.source.get("total_pages"),
            "extraction": run.extraction,
            "model": run.model_version,
            "provider": run.provider,
            "created_at": run.created_at,
            "locations": [{**loc, "label": STATEMENT_LABELS[loc["statement"]]} for loc in run.locations],
            "pages_sent": run.pages_sent,
            "rows": rows,
            "checks": run.checks,
            "attempts": run.attempts,
            "score": {k: v for k, v in (score or {}).items() if k != "fields"} if score else None,
            "pages": {str(p["number"]): p["text"] for p in cache["pages"]},
        }
        (data_dir / f"{slug}.json").write_text(json.dumps(detail, ensure_ascii=False), "utf-8")
        xlsx = results_dir / f"{slug}.xlsx"
        if xlsx.exists():
            shutil.copy2(xlsx, downloads / f"tieout-{slug}.xlsx")
        index.append({
            "slug": slug,
            "company": detail["company"],
            "short": detail["short"],
            "sector": detail["sector"],
            "fiscal_year": (run.extraction or {}).get("fiscal_year"),
            "unit": run.unit,
            "total_pages": detail["total_pages"],
            "pages_sent": len(run.pages_sent),
            "attempts": len(run.attempts),
            "latency_s": run.latency_s,
            "accuracy": score["accuracy"] if score else None,
            "correct": score["correct"] if score else None,
            "total": score["total"] if score else None,
            "exact": sum(1 for f in score["fields"] if f["outcome"] == "correct") if score else None,
            "gold_values": sum(1 for f in score["fields"] if f["gold"] is not None) if score else None,
            "grounding_rate": score["grounding_rate"] if score else None,
            "checks_passed": score["checks_passed"] if score else None,
            "checks_total": score["checks_total"] if score else None,
        })

    comps = results_dir / "peer-snapshot.xlsx"
    if comps.exists():
        shutil.copy2(comps, downloads / "tieout-peer-snapshot.xlsx")
    served = sorted({json.loads((results_dir / f"{r['slug']}.json").read_text("utf-8"))["model_version"] for r in index})
    site_summary = {"totals": summary["totals"], "provider": summary["provider"],
                    "model": ", ".join(served) or summary["model"],
                    "per_field": summary["per_field"], "reports": index}
    out = data_dir / "summary.json"
    out.write_text(json.dumps(site_summary, ensure_ascii=False, indent=1), "utf-8")
    return out
