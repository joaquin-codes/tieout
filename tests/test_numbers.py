import pytest

from tieout.numbers import appears_on_page, decimals_in, detect_decimal, parse_printed


@pytest.mark.parametrize(
    ("printed", "decimal", "expected"),
    [
        ("4,566.4", ".", 4566.4),
        ("(842.1)", ".", -842.1),
        ("-12.3", ".", -12.3),
        ("\u201312.3", ".", -12.3),  # en dash used as a minus sign
        ("\u221212.3", ".", -12.3),  # real minus sign
        ("4.566,4", ",", 4566.4),
        ("(1.234,5)", ",", -1234.5),
        ("2,339,288", ".", 2339288.0),
        ("1 234,5", ",", 1234.5),
        ("-", ".", 0.0),
        ("\u2013", ".", 0.0),
        ("", ".", None),
        (None, ".", None),
        ("n/a", ".", None),
        ("EUR 12.5m", ".", 12.5),
    ],
)
def test_parse_printed(printed, decimal, expected):
    assert parse_printed(printed, decimal) == expected


def test_detect_decimal():
    assert detect_decimal("Revenue 4,566.4 4,511.2 EBIT 1,201.0") == "."
    assert detect_decimal("Umsatz 4.566,4 4.511,2 EBIT 1.201,0") == ","


def test_decimals_in():
    assert decimals_in("4,566.4") == 1
    assert decimals_in("(12.35)") == 2
    assert decimals_in("2,339,288") == 0
    assert decimals_in("4.566,40", ",") == 2


def test_appears_on_page_whole_tokens_only():
    page = "Revenue 4,566.4 4,511.2\nIncome taxes (41.7) (33.1)"
    assert appears_on_page("4,566.4", page)
    assert appears_on_page("(41.7)", page)
    assert appears_on_page("-41.7", page)  # sign style may differ from the page
    assert not appears_on_page("566.4", page)  # partial hit inside 4,566.4
    assert not appears_on_page("4,566", page)  # partial hit, decimals cut off
    assert not appears_on_page("1,234.5", page)


def test_appears_on_page_ignores_layout_whitespace():
    assert appears_on_page("1,753.5", "Total assets 1, 753.5   1,642.1")
