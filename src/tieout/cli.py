"""Command line: tieout locate | extract | eval | site | comps | doctor."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from rich.console import Console
from rich.table import Table

from tieout import __version__
from tieout.config import load_env, mask
from tieout.providers import (
    DEFAULT_MODELS,
    KEY_NAMES,
    ProviderError,
    RecordingProvider,
    ReplayProvider,
    make_provider,
)

console = Console()
STATUS_STYLE = {"pass": "green", "fail": "bold red", "warn": "yellow", "skip": "dim"}


def _provider(args, env):
    model = args.model or DEFAULT_MODELS[args.provider]
    if getattr(args, "replay", None):
        return ReplayProvider(args.replay, args.provider, model)
    live = make_provider(args.provider, model, env)
    if getattr(args, "record", None):
        return RecordingProvider(live, args.record)
    return live


def cmd_locate(args) -> int:
    from tieout.locate import locate
    from tieout.pdf import load_pdf

    doc = load_pdf(args.pdf)
    table = Table(title=f"{doc.name}: {doc.total_pages} pages", title_justify="left")
    for col in ("Statement", "Pages", "Score", "Why", "Runners-up"):
        table.add_column(col)
    for loc in locate(doc):
        table.add_row(loc.label, ", ".join(map(str, loc.pages)), f"{loc.score:.2f}", "; ".join(loc.reasons),
                      ", ".join(f"p.{r.page} ({r.score:.1f})" for r in loc.runners_up))
    console.print(table)
    return 0


def _print_run(run) -> None:
    from tieout.schema import FIELDS

    ext = run.extraction or {}
    table = Table(title=f"{run.company}  |  FY{ext.get('fiscal_year')}  |  {ext.get('currency')} {ext.get('unit')}",
                  title_justify="left")
    for col in ("Line item", "Current", "Prior", "Page", "Found"):
        table.add_column(col, justify="left" if col == "Line item" else "right")
    for spec in FIELDS:
        cur, pri = run.figure(spec.key, "current") or {}, run.figure(spec.key, "prior") or {}
        found = cur.get("grounded")
        table.add_row(spec.label, cur.get("printed") or "-", pri.get("printed") or "-", str(cur.get("page") or ""),
                      "" if found is None else ("[green]yes[/]" if found else "[red]NO[/]"))
    console.print(table)
    checks = Table(title="Tie-out", title_justify="left")
    checks.add_column("Check")
    checks.add_column("Result")
    checks.add_column("Detail", overflow="fold")
    for c in run.checks:
        checks.add_row(c["name"], f"[{STATUS_STYLE[c['status']]}]{c['status'].upper()}[/]", c["detail"])
    console.print(checks)
    usage = run.usage
    console.print(f"[dim]{run.provider}/{run.model_version}, {len(run.attempts)} attempt(s), "
                  f"{usage.input_tokens:,} tokens in, {usage.output_tokens:,} out, {run.latency_s:.1f}s[/]")


def cmd_extract(args) -> int:
    from tieout.excel import write_workbook
    from tieout.extract import run_pipeline
    from tieout.pdf import load_pdf

    env, _ = load_env(args.env)
    provider = _provider(args, env)
    doc = load_pdf(args.pdf)
    with console.status(f"Reading {doc.name} ({doc.total_pages} pages) with {provider.name}/{provider.model}..."):
        run = run_pipeline(doc, provider, repair=not args.no_repair)
    _print_run(run)
    out = Path(args.output or Path(args.pdf).with_suffix(".xlsx").name)
    write_workbook(run, out)
    console.print(f"[bold green]Excel written:[/] {out}")
    if args.json:
        Path(args.json).write_text(json.dumps(run.to_dict(), indent=1, ensure_ascii=False), "utf-8")
        console.print(f"[green]JSON written:[/] {args.json}")
    return 0 if run.ok else 2


def cmd_eval(args) -> int:
    from tieout.evaluate import run_eval

    env, _ = load_env(args.env)
    provider = _provider(args, env)

    def report(entry, run, score, error=None):
        if error:
            console.print(f"  {entry['company']:<28} [red]failed:[/] {error[:200]}")
        elif score:
            colour = "green" if score.accuracy >= 0.95 else "yellow" if score.accuracy >= 0.8 else "red"
            console.print(f"  {entry['company']:<28} [{colour}]{score.correct}/{score.total} correct[/]  "
                          f"grounded {score.grounding_rate:.0%}  checks {score.checks_passed}/{score.checks_total}  "
                          f"attempts {score.attempts}  {score.latency_s:.1f}s")
        else:
            console.print(f"  {entry['company']:<28} extracted (no gold labels yet)")

    console.print(f"[bold]Tieout eval[/]  {provider.name}/{provider.model}  "
                  f"{'(offline replay)' if args.offline else ''}")
    summary = run_eval(args.manifest, provider, reports_dir=args.reports, cache_dir=args.cache,
                       gold_dir=args.gold, out_dir=args.out, offline=args.offline, only=args.only,
                       on_report=report)
    t = summary["totals"]
    if t["reports"]:
        console.print(f"\n[bold]{t['correct']}/{t['fields']} fields correct ({t['accuracy']:.1%})[/], "
                      f"{t['hallucinated']} hallucinated, grounding {t['grounding_rate']:.1%}, "
                      f"checks {t['checks_passed']}/{t['checks_total']}")
    if summary.get("failures"):
        console.print(f"[yellow]{len(summary['failures'])} report(s) failed. Run the same command again to retry "
                      "only those (with --record, finished reports are reused).[/]")
    console.print(f"[dim]Results in {args.out}[/]")
    if summary.get("failures"):
        return 1
    if args.min_accuracy is not None and t["accuracy"] < args.min_accuracy:
        console.print(f"[red]Accuracy {t['accuracy']:.1%} is below the required {args.min_accuracy:.0%}.[/]")
        return 1
    return 0


def cmd_site(args) -> int:
    from tieout.site import build_site_data

    out = build_site_data(args.results, args.cache, args.manifest, args.web)
    console.print(f"[green]Site data written:[/] {out}")
    return 0


def cmd_comps(args) -> int:
    from tieout.excel import write_comps
    from tieout.extract import RunResult

    runs = [RunResult.from_dict(json.loads(Path(p).read_text("utf-8"))) for p in args.results]
    write_comps(runs, args.output)
    console.print(f"[green]Peer snapshot written:[/] {args.output}")
    return 0


def cmd_doctor(args) -> int:
    from tieout.extract import TOOL  # noqa: F401  (import check)
    from tieout.providers.base import ToolSpec

    env, path = load_env(args.env)
    console.print(f"Tieout {__version__}, Python {sys.version.split()[0]}")
    console.print(f".env file: {path or '[yellow]not found[/] (looked for --env, TIEOUT_ENV, ./.env, ../.env)'}")
    for key in KEY_NAMES.values():
        console.print(f"  {key}: {mask(env.get(key))}")
    if not env.get(KEY_NAMES[args.provider]):
        console.print(f"[red]No {KEY_NAMES[args.provider]}. Add it to your .env file.[/]")
        return 1
    provider = make_provider(args.provider, args.model, env)
    if args.provider == "gemini":
        try:
            models = provider.list_models()  # type: ignore[attr-defined]
            flash = [m for m in models if "flash" in m][:8]
            console.print(f"  Gemini models available: {len(models)} (flash: {', '.join(flash)})")
        except ProviderError as exc:
            console.print(f"[red]Could not list models: {exc}[/]")
            return 1
    ping = ToolSpec(
        name="ping",
        description="Confirm the connection works.",
        parameters_openapi={"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]},
        parameters_jsonschema={"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]},
    )
    try:
        result = provider.call_tool(system="Call the ping tool with ok set to true.", user="ping", tool=ping)
    except ProviderError as exc:
        console.print(f"[red]Tool call failed: {exc}[/]")
        return 1
    console.print(f"  Tool call works: {provider.name}/{result.model} answered {result.args} "
                  f"in {result.latency_s:.1f}s")
    console.print("[bold green]All good.[/]")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tieout", description="Annual report PDFs in, tied-out Excel out.")
    parser.add_argument("--version", action="version", version=f"tieout {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_provider_args(p, replay=True):
        p.add_argument("--provider", choices=sorted(DEFAULT_MODELS), default="gemini")
        p.add_argument("--model", help="Model name (default: gemini-flash-latest / claude-sonnet-5-5).")
        p.add_argument("--env", help="Path to a .env file with your API key.")
        if replay:
            group = p.add_mutually_exclusive_group()
            group.add_argument("--record", metavar="DIR", help="Save every model response to DIR.")
            group.add_argument("--replay", metavar="DIR", help="Answer from recordings in DIR (no API key needed).")

    p = sub.add_parser("locate", help="Show which pages hold the statements (free, no model).")
    p.add_argument("pdf")
    p.set_defaults(func=cmd_locate)

    p = sub.add_parser("extract", help="Extract one report to Excel.")
    p.add_argument("pdf")
    p.add_argument("-o", "--output", help="Excel file to write.")
    p.add_argument("--json", help="Also write the full run as JSON.")
    p.add_argument("--no-repair", action="store_true", help="Skip the second, self-correcting attempt.")
    add_provider_args(p)
    p.set_defaults(func=cmd_extract)

    p = sub.add_parser("eval", help="Run the eval suite against hand-checked figures.")
    p.add_argument("--manifest", default="evals/reports.yaml")
    p.add_argument("--reports", default="reports", help="Folder with the report PDFs.")
    p.add_argument("--cache", default="evals/cache")
    p.add_argument("--gold", default="evals/gold")
    p.add_argument("--out", default="evals/results")
    p.add_argument("--offline", action="store_true", help="Use cached pages instead of the PDFs.")
    p.add_argument("--only", nargs="*", help="Only these report slugs.")
    p.add_argument("--min-accuracy", type=float, help="Exit 1 if accuracy is below this (e.g. 0.95).")
    add_provider_args(p)
    p.set_defaults(func=cmd_eval)

    p = sub.add_parser("site", help="Build the showcase site's data from eval results.")
    p.add_argument("--results", default="evals/results")
    p.add_argument("--cache", default="evals/cache")
    p.add_argument("--manifest", default="evals/reports.yaml")
    p.add_argument("--web", default="web")
    p.set_defaults(func=cmd_site)

    p = sub.add_parser("comps", help="Combine run JSON files into a one-sheet peer snapshot.")
    p.add_argument("results", nargs="+")
    p.add_argument("-o", "--output", default="peer-snapshot.xlsx")
    p.set_defaults(func=cmd_comps)

    p = sub.add_parser("doctor", help="Check your setup and API key.")
    add_provider_args(p, replay=False)
    p.set_defaults(func=cmd_doctor)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except ProviderError as exc:
        console.print(f"[bold red]Model error:[/] {exc}")
        return 1
    except FileNotFoundError as exc:
        console.print(f"[bold red]File not found:[/] {exc.filename or exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
