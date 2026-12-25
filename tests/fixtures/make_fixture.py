"""Generate a small, fictional annual report used by the tests and the offline demo.

Example Industries AG does not exist. Its figures are made up but internally consistent, so
every tie-out check should pass. Run: python tests/fixtures/make_fixture.py
"""

from __future__ import annotations

from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

OUT = Path(__file__).with_name("example-annual-report.pdf")
W, H = A4


def statement(c: canvas.Canvas, title: str | None, subtitle: str, rows: list[tuple[str, str, str, bool]]) -> None:
    y = H - 70
    if title:
        c.setFont("Helvetica-Bold", 15)
        c.drawString(50, y, title)
        y -= 22
    c.setFont("Helvetica", 9)
    c.drawString(50, y, subtitle)
    c.drawRightString(440, y, "2025")
    c.drawRightString(530, y, "2024")
    y -= 20
    for label, cur, pri, bold in rows:
        c.setFont("Helvetica-Bold" if bold else "Helvetica", 9.5)
        c.drawString(50, y, label)
        c.drawRightString(440, y, cur)
        c.drawRightString(530, y, pri)
        y -= 16 if label else 8


def prose(c: canvas.Canvas, title: str, paragraphs: list[str]) -> None:
    c.setFont("Helvetica-Bold", 15)
    c.drawString(50, H - 70, title)
    c.setFont("Helvetica", 10)
    y = H - 100
    for para in paragraphs:
        words, line = para.split(), ""
        for w in words:
            if c.stringWidth(f"{line} {w}", "Helvetica", 10) > 480:
                c.drawString(50, y, line)
                y -= 14
                line = w
            else:
                line = f"{line} {w}".strip()
        c.drawString(50, y, line)
        y -= 24


def build() -> Path:
    c = canvas.Canvas(str(OUT), pagesize=A4)
    c.setTitle("Example Industries AG - Annual Report 2025")

    c.setFont("Helvetica-Bold", 28)
    c.drawString(50, H - 200, "Example Industries AG")
    c.setFont("Helvetica", 16)
    c.drawString(50, H - 230, "Annual Report 2025")
    c.setFont("Helvetica", 9)
    c.drawString(50, 60, "A fictional company used to test Tieout. All figures are invented.")
    c.showPage()

    c.setFont("Helvetica-Bold", 15)
    c.drawString(50, H - 70, "Table of contents")
    c.setFont("Helvetica", 10)
    for i, (name, page) in enumerate([("Key figures", 3), ("Letter from the CEO", 4),
                                      ("Consolidated income statement", 5), ("Consolidated balance sheet", 6),
                                      ("Consolidated cash flow statement", 8), ("Notes", 9)]):
        c.drawString(50, H - 100 - i * 18, f"{name} " + "." * 60 + f" {page}")
    c.showPage()

    statement(c, "Key figures", "in EURm", [
        ("Revenue", "1,284.6", "1,197.3", False), ("EBITDA", "291.6", "251.7", False),
        ("EBIT", "195.4", "160.3", False), ("Profit after tax", "131.9", "107.6", False),
        ("Free cash flow", "76.2", "66.2", False), ("Employees", "4,120", "3,980", False),
    ])
    c.showPage()

    prose(c, "Letter from the CEO", [
        "Dear shareholders, 2025 was a year of steady progress. Revenue grew by seven percent and our "
        "operating result improved in every region. Our consolidated income statement shows the results "
        "of disciplined pricing and lower energy costs.",
        "We kept investing in our plants and paid a higher dividend while reducing debt.",
    ])
    c.showPage()

    statement(c, "Consolidated income statement", "in EURm", [
        ("Revenue", "1,284.6", "1,197.3", True), ("Cost of sales", "(842.1)", "(801.9)", False),
        ("Gross profit", "442.5", "395.4", True), ("Selling expenses", "(171.3)", "(160.2)", False),
        ("Administrative expenses", "(88.4)", "(84.7)", False), ("Other operating income", "12.6", "9.8", False),
        ("Operating result (EBIT)", "195.4", "160.3", True), ("Financial result", "(21.8)", "(19.6)", False),
        ("Profit before tax", "173.6", "140.7", True), ("Income taxes", "(41.7)", "(33.1)", False),
        ("Profit after tax", "131.9", "107.6", True), ("", "", "", False),
        ("thereof attributable to shareholders of the parent", "127.2", "104.1", False),
        ("thereof attributable to non-controlling interests", "4.7", "3.5", False),
        ("Earnings per share (EUR)", "2.54", "2.08", False),
    ])
    c.showPage()

    statement(c, "Consolidated balance sheet", "Assets  in EURm", [
        ("Intangible assets", "212.8", "209.4", False), ("Property, plant and equipment", "861.5", "815.0", False),
        ("Other non-current assets", "28.1", "27.4", False), ("Non-current assets", "1,102.4", "1,051.8", True),
        ("Inventories", "248.7", "231.5", False), ("Trade receivables", "196.3", "188.0", False),
        ("Other current assets", "41.2", "39.6", False), ("Cash and cash equivalents", "164.9", "131.2", False),
        ("Current assets", "651.1", "590.3", True), ("Total assets", "1,753.5", "1,642.1", True),
    ])
    c.showPage()

    statement(c, None, "Equity and liabilities  in EURm", [
        ("Issued capital", "50.0", "50.0", False), ("Reserves and retained earnings", "731.4", "663.1", False),
        ("Non-controlling interests", "31.2", "26.3", False), ("Total equity", "812.6", "739.4", True),
        ("Non-current financial liabilities", "402.5", "418.6", False), ("Provisions", "160.7", "153.3", False),
        ("Non-current liabilities", "563.2", "571.9", True), ("Trade payables", "211.4", "189.5", False),
        ("Current financial liabilities", "88.9", "71.2", False), ("Other current liabilities", "77.4", "70.1", False),
        ("Current liabilities", "377.7", "330.8", True), ("Total equity and liabilities", "1,753.5", "1,642.1", True),
    ])
    c.showPage()

    statement(c, "Consolidated cash flow statement", "in EURm", [
        ("Profit after tax", "131.9", "107.6", False), ("Depreciation and amortisation", "96.2", "91.4", False),
        ("Change in working capital", "(18.4)", "(12.9)", False), ("Income taxes paid", "(38.0)", "(30.2)", False),
        ("Other non-cash items", "7.1", "4.6", False), ("Cash flow from operating activities", "178.8", "160.5", True),
        ("Payments for property, plant and equipment", "(102.6)", "(94.3)", False),
        ("Payments for intangible assets", "(8.9)", "(7.7)", False), ("Proceeds from disposals", "3.4", "2.1", False),
        ("Cash flow from investing activities", "(108.1)", "(99.9)", True), ("Dividends paid", "(49.8)", "(45.3)", False),
        ("Net change in borrowings", "12.8", "(8.4)", False), ("Cash flow from financing activities", "(37.0)", "(53.7)", True),
        ("Change in cash and cash equivalents", "33.7", "6.9", False),
        ("Cash and cash equivalents at the end of the year", "164.9", "131.2", True),
    ])
    c.showPage()

    prose(c, "Notes to the consolidated financial statements", [
        "1. Accounting policies. The consolidated financial statements are prepared in accordance with IFRS. "
        "Revenue is recognised when control of the goods passes to the customer. The income statement uses "
        "the cost of sales method.",
        "2. Revenue. Revenue of EUR 1,284.6 million (2024: EUR 1,197.3 million) relates mainly to the sale of "
        "industrial components in Europe.",
    ])
    c.showPage()
    c.save()
    return OUT


if __name__ == "__main__":
    print(build())
