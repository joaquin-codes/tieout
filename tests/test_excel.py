from openpyxl import load_workbook

from conftest import ScriptedProvider
from tieout.excel import write_comps, write_workbook
from tieout.extract import run_pipeline


def test_workbook_has_values_formulas_and_sources(tmp_path, example_doc, example_args):
    run = run_pipeline(example_doc, ScriptedProvider(example_args))
    path = write_workbook(run, tmp_path / "out.xlsx")
    wb = load_workbook(path)
    assert wb.sheetnames == ["Summary", "Sources", "Checks", "About"]
    ws = wb["Summary"]
    assert ws["B2"].value == "Example Industries AG"
    cells = {ws.cell(row=r, column=2).value: r for r in range(1, ws.max_row + 1)}
    rev = cells["Revenue"]
    assert ws.cell(row=rev, column=3).value == 1284.6
    assert ws.cell(row=rev, column=4).value == 1197.3
    assert ws.cell(row=rev, column=5).value.startswith("=IF(")  # change is a live formula
    assert "Page 5" in ws.cell(row=rev, column=3).comment.text
    assert ws.cell(row=rev, column=8).value == "✓ tied"
    margin = cells["EBIT margin"]
    assert "/C" in ws.cell(row=margin, column=3).value
    sources = wb["Sources"]
    assert sources["D3"].value == "1,284.6"
    checks = [wb["Checks"].cell(row=r, column=3).value for r in range(3, wb["Checks"].max_row + 1)]
    assert "FAIL" not in checks


def test_flagged_rows_say_review(tmp_path, example_doc, example_args):
    example_args["figures"]["total_equity"]["current"] = "821.6"
    run = run_pipeline(example_doc, ScriptedProvider(example_args), repair=False)
    ws = load_workbook(write_workbook(run, tmp_path / "flag.xlsx"))["Summary"]
    row = next(r for r in range(1, ws.max_row + 1) if ws.cell(row=r, column=2).value == "Total equity")
    assert ws.cell(row=row, column=8).value == "! review"


def test_comps_sheet(tmp_path, example_doc, example_args):
    run = run_pipeline(example_doc, ScriptedProvider(example_args))
    ws = load_workbook(write_comps([run, run], tmp_path / "comps.xlsx"))["Comps"]
    assert ws["B6"].value == "Example Industries AG"
    assert ws["D6"].value == 1284.6
    assert ws["G6"].value == '=IFERROR(F6/D6,"")'
