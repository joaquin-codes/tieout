"""End to end on the fictional report: locate, extract, tie out, repair."""

import copy

from conftest import ScriptedProvider
from tieout.extract import run_pipeline


def statuses(run):
    return {c["id"]: c["status"] for c in run.checks}


def test_clean_run_ties_out(example_doc, example_args):
    provider = ScriptedProvider(example_args)
    run = run_pipeline(example_doc, provider)
    assert run.ok
    assert len(provider.calls) == 1  # no repair needed
    s = statuses(run)
    assert s["grounding"] == "pass"
    assert s["balance_current"] == s["balance_prior"] == "pass"
    assert s["tax_current"] == s["gross_current"] == "pass"
    assert s["unit"] == "pass"
    assert run.value_m("revenue", "current") == 1284.6
    assert run.value_m("capex", "prior") == -94.3


def test_only_statement_pages_are_sent(example_doc, example_args):
    provider = ScriptedProvider(example_args)
    run_pipeline(example_doc, provider)
    user = provider.calls[0]["user"]
    assert "=== PAGE 5 ===" in user and "=== PAGE 7 ===" in user
    assert "=== PAGE 3 ===" not in user  # key figures decoy
    assert run_pipeline(example_doc, ScriptedProvider(example_args)).pages_sent == [5, 6, 7, 8]


def test_hallucinated_figure_triggers_repair(example_doc, example_args):
    bad = copy.deepcopy(example_args)
    bad["figures"]["total_equity"]["current"] = "821.6"  # transposed digits, not on the page
    provider = ScriptedProvider(bad, example_args)
    run = run_pipeline(example_doc, provider)
    assert len(provider.calls) == 2
    repair_prompt = provider.calls[1]["user"]
    assert "'821.6' was not found on page 7" in repair_prompt
    assert "Assets = equity + liabilities" in repair_prompt
    assert run.ok and run.attempts[1]["accepted"]


def test_repair_is_rejected_if_it_is_worse(example_doc, example_args):
    bad = copy.deepcopy(example_args)
    bad["figures"]["revenue"]["current"] = "1,284.7"
    worse = copy.deepcopy(bad)
    worse["figures"]["ebit"]["current"] = "999.9"
    worse["figures"]["cash"]["current"] = "1.0"
    run = run_pipeline(example_doc, ScriptedProvider(bad, worse))
    assert run.attempts[0]["accepted"] and not run.attempts[1]["accepted"]
    assert run.figure("revenue", "current")["grounded"] is False


def test_wrong_page_citation_is_caught(example_doc, example_args):
    bad = copy.deepcopy(example_args)
    bad["figures"]["cash"]["page"] = 8  # cash appears on page 6, and on page 8 only as an end-of-year total
    bad["figures"]["revenue"]["page"] = 6
    run = run_pipeline(example_doc, ScriptedProvider(bad), repair=False)
    assert run.figure("revenue", "current")["grounded"] is False
    assert statuses(run)["grounding"] == "fail"


def test_wrong_unit_is_caught(example_doc, example_args):
    bad = copy.deepcopy(example_args)
    bad["unit"] = "thousands"
    run = run_pipeline(example_doc, ScriptedProvider(bad), repair=False)
    assert statuses(run)["unit"] == "fail"


def test_schema_violation_is_survivable(example_doc, example_args):
    provider = ScriptedProvider({"company": "X"}, example_args)
    run = run_pipeline(example_doc, provider)
    assert "did not match the schema" in run.attempts[0]["issues"][0]
    assert run.ok


def test_cache_keys_are_stable_and_distinct(example_doc, example_args):
    bad = copy.deepcopy(example_args)
    bad["figures"]["revenue"]["current"] = "9.9"
    provider = ScriptedProvider(bad, example_args)
    run_pipeline(example_doc, provider)
    keys = [c["cache_key"] for c in provider.calls]
    assert keys[0].endswith("attempt1") and keys[1].endswith("attempt2")
    assert keys[0].startswith(example_doc.sha256)
