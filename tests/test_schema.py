import json

from tieout.schema import FIELD_KEYS, Extraction, tool_parameters


def test_openapi_dialect_uses_nullable_and_no_type_arrays():
    schema = json.dumps(tool_parameters("openapi"))
    assert '"nullable": true' in schema
    assert '["string", "null"]' not in schema


def test_jsonschema_dialect_uses_type_arrays():
    schema = json.dumps(tool_parameters("jsonschema"))
    assert '"nullable"' not in schema
    assert '["string", "null"]' in schema


def test_every_field_is_required_in_the_tool():
    params = tool_parameters("openapi")
    assert params["properties"]["figures"]["required"] == list(FIELD_KEYS)


def test_extraction_normalises_sloppy_model_output():
    ext = Extraction.model_validate({
        "company": "X AG", "fiscal_year": "Jan-Dec 2025", "prior_year": "20241", "currency": "€",
        "unit": "EUR thousand",
        "figures": {"revenue": {"row_label": " Revenue ", "page": "12", "current": "1,000", "prior": ""},
                    "made_up_field": {"current": "1"}},
    })
    assert ext.unit == "thousands"
    assert ext.currency == "EUR"
    assert ext.fiscal_year == "2025"
    assert ext.prior_year == "2024"  # footnote mark stripped
    assert ext.figures["revenue"].page == 12
    assert ext.figures["revenue"].prior is None
    assert set(ext.figures) == set(FIELD_KEYS)  # unknown keys dropped, missing ones filled
