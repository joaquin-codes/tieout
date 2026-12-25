from tieout.locate import locate, score_page, selected_pages
from tieout.pdf import Document, Page


def test_finds_statements_in_example_report(example_doc):
    found = {loc.statement: loc.pages for loc in locate(example_doc)}
    assert found == {"income": [5], "balance": [6, 7], "cashflow": [8]}


def test_skips_table_of_contents_and_key_figures(example_doc):
    picked = selected_pages(locate(example_doc))
    assert 2 not in picked  # contents page mentions every statement title
    assert 3 not in picked  # key figures page has numbers but is not a statement


def test_every_pick_explains_itself(example_doc):
    for loc in locate(example_doc):
        assert loc.reasons, loc.statement
        assert loc.score > 5


def test_notes_page_loses_to_statement():
    notes = Page(1, "Notes to the consolidated income statement. Revenue is recognised when control passes. " * 40)
    statement = Page(2, "Consolidated income statement\nin EURm 2025 2024\nRevenue 100.0 90.0\n"
                        "Cost of sales (60.0) (55.0)\nGross profit 40.0 35.0\nProfit before tax 20.0 18.0\n"
                        "Income tax (5.0) (4.5)\nProfit after tax 15.0 13.5")
    assert score_page(statement, "income").score > score_page(notes, "income").score
    doc = Document(name="t", sha256="x", total_pages=2, pages=[notes, statement])
    assert locate(doc)[0].pages == [2]
