import json

import yaml

from conftest import EXAMPLE_PDF, ScriptedProvider
from tieout.evaluate import run_eval, score
from tieout.extract import run_pipeline
from tieout.providers import RecordingProvider, ReplayProvider


def gold_from(args):
    from tieout.numbers import parse_printed

    return {
        "company": args["company"],
        "unit": args["unit"],
        "fields": {k: {"current": parse_printed(v["current"]), "prior": parse_printed(v["prior"]), "page": v["page"]}
                   for k, v in args["figures"].items()},
    }


def test_scoring_outcomes(example_doc, example_args):
    gold = gold_from(example_args)
    gold["fields"]["gross_profit"] = {"current": None, "prior": None}  # pretend it isn't printed
    example_args["figures"]["revenue"]["current"] = "1,284.7"  # wrong but present on no page
    example_args["figures"]["cash"]["prior"] = None  # missed
    run = run_pipeline(example_doc, ScriptedProvider(example_args), repair=False)
    rs = score(run, gold, "example")
    outcomes = {(f.field, f.period): f.outcome for f in rs.fields}
    assert outcomes[("revenue", "current")] == "wrong"
    assert outcomes[("cash", "prior")] == "missed"
    assert outcomes[("gross_profit", "current")] == "hallucinated"
    assert outcomes[("ebit", "current")] == "correct"
    assert rs.total == 30 and rs.correct == 26


def test_units_are_compared_in_millions(example_doc, example_args):
    gold = gold_from(example_args)
    gold["unit"] = "thousands"
    gold["fields"] = {k: {p: (v[p] * 1000 if v[p] is not None else None) for p in ("current", "prior")}
                      for k, v in gold["fields"].items()}
    run = run_pipeline(example_doc, ScriptedProvider(example_args))
    assert score(run, gold, "example").accuracy == 1.0


def test_eval_records_then_replays_offline(tmp_path, example_args):
    reports, cache, gold_dir, rec = (tmp_path / d for d in ("reports", "cache", "gold", "rec"))
    reports.mkdir()
    gold_dir.mkdir()
    (reports / "example.pdf").write_bytes(EXAMPLE_PDF.read_bytes())
    (gold_dir / "example.json").write_text(json.dumps(gold_from(example_args)))
    manifest = tmp_path / "reports.yaml"
    manifest.write_text(yaml.safe_dump({"reports": [{"slug": "example", "company": "Example", "file": "example.pdf"}]}))

    live = RecordingProvider(ScriptedProvider(example_args), rec)
    summary = run_eval(manifest, live, reports_dir=reports, cache_dir=cache, gold_dir=gold_dir, out_dir=tmp_path / "out")
    assert summary["totals"]["accuracy"] == 1.0
    assert (cache / "example.json").exists() and list(rec.glob("*.json"))

    (reports / "example.pdf").unlink()  # offline mode must not need the PDF
    replay = ReplayProvider(rec, "scripted", "scripted-1")
    again = run_eval(manifest, replay, reports_dir=reports, cache_dir=cache, gold_dir=gold_dir,
                     out_dir=tmp_path / "out2", offline=True)
    assert again["totals"] == {**summary["totals"], "latency_s": again["totals"]["latency_s"]}
    assert (tmp_path / "out2" / "summary.md").read_text().startswith("# Eval results")
    assert (tmp_path / "out2" / "peer-snapshot.xlsx").exists()


def test_a_failing_report_does_not_stop_the_eval(tmp_path, example_args):
    from tieout.providers import ProviderError

    class Flaky(ScriptedProvider):
        def call_tool(self, **kw):
            if len(self.calls) == 0:
                self.calls.append(kw)
                raise ProviderError("HTTP 429: quota", 429)
            return super().call_tool(**kw)

    reports, gold_dir = tmp_path / "reports", tmp_path / "gold"
    reports.mkdir()
    gold_dir.mkdir()
    entries = []
    for slug in ("one", "two"):
        (reports / f"{slug}.pdf").write_bytes(EXAMPLE_PDF.read_bytes())
        (gold_dir / f"{slug}.json").write_text(json.dumps(gold_from(example_args)))
        entries.append({"slug": slug, "company": slug, "file": f"{slug}.pdf"})
    manifest = tmp_path / "reports.yaml"
    manifest.write_text(yaml.safe_dump({"reports": entries}))
    summary = run_eval(manifest, Flaky(example_args), reports_dir=reports, cache_dir=tmp_path / "c",
                       gold_dir=gold_dir, out_dir=tmp_path / "out")
    assert [f["slug"] for f in summary["failures"]] == ["one"]
    assert summary["totals"]["reports"] == 1 and summary["totals"]["accuracy"] == 1.0
