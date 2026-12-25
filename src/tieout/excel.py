"""Excel output an analyst can drop into a model: live formulas, sources on every cell, checks visible."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from tieout import __version__
from tieout.extract import RunResult
from tieout.schema import FIELDS, PERIODS, STATEMENT_LABELS

NAVY = "1F2A44"
INK = "1B1B1B"
MUTED = "6B7280"
RULE = "D1D5DB"
SECTION = "EEF1F5"
GOOD = "1E7B4F"
WARN = "B45309"
BAD = "B91C1C"

FONT = "Calibri"
NUM = '#,##0.0;(#,##0.0);"-"'
PCT = '0.0%;-0.0%;"-"'
THIN = Side(style="thin", color=RULE)


def _font(**kw) -> Font:
    return Font(name=FONT, size=kw.pop("size", 10), color=kw.pop("color", INK), **kw)


def _header(ws: Worksheet, row: int, labels: Iterable[str], start_col: int = 2) -> None:
    for i, label in enumerate(labels):
        cell = ws.cell(row=row, column=start_col + i, value=label)
        cell.font = _font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=NAVY)
        cell.alignment = Alignment(horizontal="left" if i == 0 else "right", vertical="center")
    ws.row_dimensions[row].height = 20


def _section(ws: Worksheet, row: int, label: str, width: int, start_col: int = 2) -> None:
    for col in range(start_col, start_col + width):
        ws.cell(row=row, column=col).fill = PatternFill("solid", fgColor=SECTION)
    cell = ws.cell(row=row, column=start_col, value=label.upper())
    cell.font = _font(bold=True, size=9, color=NAVY)


def _years(run: RunResult) -> tuple[str, str]:
    ext = run.extraction or {}
    current = str(ext.get("fiscal_year") or "Current")
    prior = ext.get("prior_year")
    if not prior and current.isdigit():
        prior = str(int(current) - 1)
    return f"FY{current}" if current[:1].isdigit() else current, f"FY{prior}" if prior and prior[:1].isdigit() else (prior or "Prior")


def write_workbook(run: RunResult, path: str | Path) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    _summary(ws, run)
    _sources(wb.create_sheet("Sources"), run)
    _checks(wb.create_sheet("Checks"), run)
    _about(wb.create_sheet("About"), run)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def _summary(ws: Worksheet, run: RunResult) -> None:
    ext = run.extraction or {}
    currency = ext.get("currency", "EUR")
    cy, py = _years(run)
    ws.sheet_view.showGridLines = False
    widths = {"A": 2, "B": 38, "C": 14, "D": 14, "E": 13, "F": 11, "G": 10, "H": 10}
    for col, w in widths.items():
        ws.column_dimensions[col].width = w

    ws["B2"] = run.company
    ws["B2"].font = _font(bold=True, size=16, color=NAVY)
    ws["B3"] = f"Consolidated key financials  |  {cy} vs {py}  |  {currency} m"
    ws["B3"].font = _font(color=MUTED)
    ws["B4"] = (
        f"Source: {run.source.get('name')} ({run.source.get('total_pages')} pages)  |  "
        f"extracted with {run.model_version} on {run.created_at[:10]}  |  Tieout {__version__}"
    )
    ws["B4"].font = _font(size=8, color=MUTED)

    _header(ws, 6, ["Line item", cy, py, "Change", "Change %", "Page", "Tie-out"])
    row = 7
    rows: dict[str, int] = {}
    for statement, label in STATEMENT_LABELS.items():
        _section(ws, row, label, 7)
        row += 1
        for spec in (f for f in FIELDS if f.statement == statement):
            rows[spec.key] = row
            ws.cell(row=row, column=2, value=spec.label).font = _font()
            page = None
            grounded_all = True
            has_value = False
            for col, period in zip((3, 4), PERIODS, strict=True):
                fig = run.figure(spec.key, period) or {}
                value = run.value_m(spec.key, period)
                cell = ws.cell(row=row, column=col, value=value)
                cell.number_format = NUM
                cell.font = _font()
                if value is not None:
                    has_value = True
                    page = fig.get("page") or page
                    grounded_all &= bool(fig.get("grounded"))
                    cell.comment = Comment(
                        f'Page {fig.get("page")}: "{fig.get("row_label")}" printed as {fig.get("printed")}',
                        "Tieout", width=260, height=70,
                    )
            ws.cell(row=row, column=5, value=f'=IF(AND(ISNUMBER(C{row}),ISNUMBER(D{row})),C{row}-D{row},"")').number_format = NUM
            ws.cell(row=row, column=6, value=(
                f'=IF(AND(ISNUMBER(C{row}),ISNUMBER(D{row}),D{row}<>0),(C{row}-D{row})/ABS(D{row}),"")'
            )).number_format = PCT
            ws.cell(row=row, column=7, value=f"p.{page}" if page else "")
            status = run.check_status(spec.key)
            if has_value:
                ok = grounded_all and status != "fail"
                tie = ws.cell(row=row, column=8, value="✓ tied" if ok else "! review")
                tie.font = _font(bold=True, color=GOOD if ok else WARN)
            for col in range(2, 9):
                c = ws.cell(row=row, column=col)
                c.border = Border(bottom=THIN)
                if col >= 3:
                    c.alignment = Alignment(horizontal="right")
            row += 1
        row += 1

    _section(ws, row, "Key metrics (live formulas)", 7)
    row += 1

    def ref(key: str, col: str) -> str:
        return f"{col}{rows[key]}"

    metrics = [
        ("Gross margin", lambda c: f"={ref('gross_profit', c)}/{ref('revenue', c)}", PCT),
        ("EBIT margin", lambda c: f"={ref('ebit', c)}/{ref('revenue', c)}", PCT),
        ("Net margin", lambda c: f"={ref('net_profit', c)}/{ref('revenue', c)}", PCT),
        ("Effective tax rate", lambda c: f"=ABS({ref('income_tax', c)})/{ref('profit_before_tax', c)}", PCT),
        ("Equity ratio", lambda c: f"={ref('total_equity', c)}/{ref('total_assets', c)}", PCT),
        ("Free cash flow (operating cash flow - capex)",
         lambda c: f"={ref('operating_cash_flow', c)}-ABS({ref('capex', c)})", NUM),
        ("Cash conversion (free cash flow / profit after tax)",
         lambda c: f"=({ref('operating_cash_flow', c)}-ABS({ref('capex', c)}))/{ref('net_profit', c)}", PCT),
    ]
    for label, formula, fmt in metrics:
        ws.cell(row=row, column=2, value=label).font = _font(italic=True)
        for col in ("C", "D"):
            cell = ws[f"{col}{row}"]
            cell.value = f'=IFERROR({formula(col)[1:]},"")'
            cell.number_format = fmt
            cell.font = _font(italic=True)
            cell.alignment = Alignment(horizontal="right")
        if fmt == NUM:
            ws.cell(row=row, column=5, value=f'=IF(AND(ISNUMBER(C{row}),ISNUMBER(D{row})),C{row}-D{row},"")').number_format = NUM
        else:
            ws.cell(row=row, column=5, value=f'=IF(AND(ISNUMBER(C{row}),ISNUMBER(D{row})),(C{row}-D{row})*10000,"")').number_format = '#,##0" bp";-#,##0" bp";"-"'
        for col in range(2, 9):
            ws.cell(row=row, column=col).border = Border(bottom=THIN)
        row += 1

    row += 1
    passed = sum(1 for c in run.checks if c["status"] == "pass")
    failed = sum(1 for c in run.checks if c["status"] == "fail")
    note = ws.cell(row=row, column=2, value=(
        f"Tie-out: {passed} checks passed, {failed} failed. Hover a figure for its source line; "
        "see the Sources and Checks sheets for the full trail."
    ))
    note.font = _font(size=9, color=GOOD if failed == 0 else WARN)
    ws.freeze_panes = "C7"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True


def _sources(ws: Worksheet, run: RunResult) -> None:
    ws.sheet_view.showGridLines = False
    cy, py = _years(run)
    headers = ["Line item", "Period", "As printed", "EUR m", "Row label in the report", "Page", "Found on page"]
    _header(ws, 2, headers)
    for i, w in enumerate([34, 10, 14, 12, 46, 8, 14], start=2):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.column_dimensions["A"].width = 2
    row = 3
    for spec in FIELDS:
        for period, year in zip(PERIODS, (cy, py), strict=True):
            fig = run.figure(spec.key, period) or {}
            values = [
                spec.label, year, fig.get("printed") or "", run.value_m(spec.key, period),
                fig.get("row_label") or "", fig.get("page") or "",
                "" if fig.get("grounded") is None else ("yes" if fig.get("grounded") else "NO"),
            ]
            for col, value in enumerate(values, start=2):
                cell = ws.cell(row=row, column=col, value=value)
                cell.font = _font(color=BAD if value == "NO" else INK, bold=value == "NO")
                cell.border = Border(bottom=THIN)
            ws.cell(row=row, column=5).number_format = NUM
            row += 1
    ws.freeze_panes = "C3"


def _checks(ws: Worksheet, run: RunResult) -> None:
    ws.sheet_view.showGridLines = False
    _header(ws, 2, ["Check", "Result", "Detail"])
    ws.column_dimensions["A"].width = 2
    ws.column_dimensions["B"].width = 46
    ws.column_dimensions["C"].width = 10
    ws.column_dimensions["D"].width = 100
    colors = {"pass": GOOD, "fail": BAD, "warn": WARN, "skip": MUTED}
    for row, check in enumerate(run.checks, start=3):
        ws.cell(row=row, column=2, value=check["name"]).font = _font()
        status = ws.cell(row=row, column=3, value=check["status"].upper())
        status.font = _font(bold=True, color=colors.get(check["status"], INK))
        ws.cell(row=row, column=4, value=check["detail"]).font = _font(color=MUTED)
        for col in (2, 3, 4):
            ws.cell(row=row, column=col).border = Border(bottom=THIN)


def _about(ws: Worksheet, run: RunResult) -> None:
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 2
    ws.column_dimensions["B"].width = 28
    ws.column_dimensions["C"].width = 90
    usage = run.usage
    rows = [
        ("Tool", f"Tieout {__version__}  (github.com/joaquin-codes/tieout)"),
        ("Source file", f"{run.source.get('name')}  (sha256 {run.source.get('sha256', '')[:16]}...)"),
        ("Pages sent to the model", ", ".join(map(str, run.pages_sent))),
        ("Model", f"{run.provider} / {run.model_version}"),
        ("Attempts", f"{len(run.attempts)} (a second attempt runs only when the tie-out finds problems)"),
        ("Tokens", f"{usage.input_tokens:,} in, {usage.output_tokens:,} out"),
        ("Model time", f"{run.latency_s:.1f} s"),
        ("Method", "The model copies each figure exactly as printed and cites its page. Python parses, scales "
                   "and checks every number: it must appear on the cited page, and the accounting identities must hold."),
        ("Note", "Automatically extracted. Review flagged rows before relying on the figures."),
    ]
    ws["B2"] = "About this workbook"
    ws["B2"].font = _font(bold=True, size=13, color=NAVY)
    for row, (k, v) in enumerate(rows, start=4):
        ws.cell(row=row, column=2, value=k).font = _font(bold=True)
        cell = ws.cell(row=row, column=3, value=v)
        cell.font = _font(color=MUTED)
        cell.alignment = Alignment(wrap_text=True, vertical="top")


def write_comps(runs: list[RunResult], path: str | Path) -> Path:
    """One row per company, latest year: a starting point for a trading comps sheet."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Comps"
    ws.sheet_view.showGridLines = False
    ws["B2"] = "Peer snapshot"
    ws["B2"].font = _font(bold=True, size=16, color=NAVY)
    ws["B3"] = "Latest fiscal year, EUR m. Figures extracted and tied out by Tieout; ratios are live formulas."
    ws["B3"].font = _font(color=MUTED)
    headers = ["Company", "FY", "Revenue", "Growth", "EBIT", "EBIT margin", "Profit after tax", "Net margin",
               "Total assets", "Equity ratio", "Op. cash flow", "Capex", "Free cash flow", "Tie-out"]
    _header(ws, 5, headers)
    widths = [30, 8, 12, 9, 11, 11, 13, 10, 12, 11, 12, 10, 13, 12]
    ws.column_dimensions["A"].width = 2
    for i, w in enumerate(widths, start=2):
        ws.column_dimensions[get_column_letter(i)].width = w
    for r, run in enumerate(runs, start=6):
        cy, _ = _years(run)
        passed = sum(1 for c in run.checks if c["status"] == "pass")
        hard = sum(1 for c in run.checks if c["status"] in ("pass", "fail") and c.get("severity") == "hard")
        rev_p = run.value_m("revenue", "prior")
        values = {
            "B": run.company, "C": cy, "D": run.value_m("revenue", "current"),
            "E": f'=IFERROR(D{r}/{rev_p}-1,"")' if rev_p else "",
            "F": run.value_m("ebit", "current"), "G": f'=IFERROR(F{r}/D{r},"")',
            "H": run.value_m("net_profit", "current"), "I": f'=IFERROR(H{r}/D{r},"")',
            "J": run.value_m("total_assets", "current"),
            "K": f'=IFERROR({run.value_m("total_equity", "current")}/J{r},"")'
            if run.value_m("total_equity", "current") is not None else "",
            "L": run.value_m("operating_cash_flow", "current"), "M": run.value_m("capex", "current"),
            "N": f'=IFERROR(L{r}-ABS(M{r}),"")',
            "O": f"{passed}/{hard} passed",
        }
        for col, value in values.items():
            cell = ws[f"{col}{r}"]
            cell.value = value
            cell.font = _font(bold=col == "B")
            cell.border = Border(bottom=THIN)
            if col in "DFHJLMN":
                cell.number_format = NUM
            elif col in "EGIK":
                cell.number_format = PCT
            if col != "B":
                cell.alignment = Alignment(horizontal="right")
    ws.freeze_panes = "C6"
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path
