# Tieout

**Annual report PDFs in, analyst-ready Excel out. Every figure tied to the page it came from.**

[![ci](https://github.com/joaquin-codes/tieout/actions/workflows/ci.yml/badge.svg)](https://github.com/joaquin-codes/tieout/actions/workflows/ci.yml)
![python](https://img.shields.io/badge/python-3.10%2B-1a2233)
![license](https://img.shields.io/badge/license-MIT-1a2233)

**Live demo: [tieout-joaquin.web.app](https://tieout-joaquin.web.app)**

[![Tieout showcase](docs/screenshot.png)](https://tieout-joaquin.web.app)

Pulling headline financials out of annual reports is slow, manual work, and an LLM can do it in
seconds. The hard part is trust: a model that is right 97% of the time still hides the 3% somewhere
in your spreadsheet. Tieout makes every figure prove itself:

- **It must be on the page it cites.** The model copies each figure exactly as printed and names
  the page; code then checks the page actually contains that number.
- **The accounting has to add up.** Assets equal equity plus liabilities, profit before tax plus
  tax equals profit after tax, revenue minus cost of sales equals gross profit.
- **Failures get one fix, then a flag.** The model sees the exact problems and gets one more try.
  Whatever is still wrong is marked for review, never silently passed through.

## Results

<!-- results:start -->
**116 of 116 printed figures extracted exactly, 0 made up, 46 of 46 tie-out checks passed** on four real Austrian annual reports (gemini-3.8-flash, first attempt every time). The fields a report doesn't print (ANDRITZ has no cost of sales or gross profit line) were correctly left empty: 120 of 120 fields right in total.

| Annual report 2025 | Pages | Figures exactly right | Found on cited page | Tie-out checks | Model calls | Model time |
|---|---:|---:|---:|---:|---:|---:|
| Wienerberger AG | 245 | 30 / 30 | 100% | 12 / 12 | 1 | 77 s |
| ANDRITZ AG | 159 | 26 / 26 | 100% | 10 / 10 | 1 | 23 s |
| Lenzing AG | 293 | 30 / 30 | 100% | 12 / 12 | 1 | 36 s |
| PALFINGER AG | 286 | 30 / 30 | 100% | 12 / 12 | 1 | 96 s |
| **Total** | **983** | **116 / 116** | **100%** | **46 / 46** | **4** | **233 s** |

The set is built to be awkward: Wienerberger's 245-page report has condensed decoy statements earlier on, ANDRITZ uses the nature-of-expense format, Lenzing reports a loss in EUR thousand with parentheses, and PALFINGER prints the prior year first, leaves subtotals unlabelled and hides every digit in a symbol font (see `clean_text` in `pdf.py`).
<!-- results:end -->

Gold labels are hand-checked figures from the primary statements of each report. A figure counts
as right only if it matches to the last printed digit. CI replays the recorded model answers on
every commit (`tieout eval --offline --replay`) and fails if accuracy drops below 95%.

## Try it

Needs [uv](https://docs.astral.sh/uv/) (or any Python 3.10+ with `pip install -e .`).

```bash
git clone https://github.com/joaquin-codes/tieout && cd tieout

# No API key: replays a recorded model answer on a small fictional report
uv run tieout extract tests/fixtures/example-annual-report.pdf \
  --replay tests/fixtures/recordings -o example.xlsx

# Which pages hold the statements? Free, no model involved
uv run tieout locate annual-report.pdf

# Your own report. Put GEMINI_API_KEY=... in .env (free key from Google AI Studio)
uv run tieout extract annual-report.pdf -o figures.xlsx

# Or run it on Claude instead (ANTHROPIC_API_KEY in .env)
uv run tieout extract annual-report.pdf --provider anthropic

# Check your setup
uv run tieout doctor
```

The workbook has four sheets: **Summary** (both years, change, live formulas for margins, tax
rate, equity ratio and free cash flow, the source line as a comment on every figure), **Sources**
(each figure as printed, its row label and page), **Checks** (every tie-out check and its result)
and **About** (model, tokens, time, method).

## How it works

```
PDF ──► locate ──► extract ──► tie out ──┬──► Excel / JSON
        (score     (forced     (ground +  │
         pages)     tool call)  identities)│
                         ▲                 │ problems found
                         └──── repair ◄────┘ (once)
```

1. **Locate.** Each page is scored for statement titles, typical line items and rows of figures;
   tables of contents, key-figure pages and notes are penalised. A 300-page report becomes about
   six pages of prompt, and every pick comes with its reasons (`tieout locate`).
2. **Extract.** A forced tool call (Gemini function calling or Claude tool use) returns fifteen
   headline lines for two years, each as the exact printed string plus row label and page. The
   model never converts, re-signs or computes.
3. **Tie out.** Python parses the strings (English and German number formats, parentheses,
   dashes), checks every figure is on its cited page, and checks the accounting identities with
   tolerances derived from the printed precision.
4. **Repair.** If anything fails, one more attempt with the problems listed. The better attempt wins.
5. **Write.** Excel via openpyxl, plus the full run as JSON for anything downstream.

The reasoning behind each choice, and the limits, are in [docs/DESIGN.md](docs/DESIGN.md).

## Evals

```bash
uv run tieout eval                                   # live, needs a key and the PDFs in reports/
uv run tieout eval --record evals/recordings         # live, and save the answers
uv run tieout eval --offline --replay evals/recordings   # no key, no PDFs, deterministic
```

- `evals/reports.yaml` lists the reports and where to download them (PDFs are not redistributed).
- `evals/gold/` holds the hand-checked figures.
- `evals/cache/` keeps only the pages the model saw, so evals run without the PDFs.
- `evals/recordings/` holds real model answers, keyed by document hash and attempt.
- `evals/results/` has the last run: per-report JSON, the workbooks and `summary.md`.

## Project layout

```
src/tieout/
  pdf.py        page text (pypdfium2) and the page cache
  locate.py     finds the three statements, explains why
  schema.py     the fifteen fields and the tool schema (OpenAPI and JSON Schema dialects)
  prompts.py    versioned prompts
  providers/    Gemini and Anthropic over plain REST, record and replay
  extract.py    the pipeline: locate, extract, tie out, repair
  numbers.py    printed figures to numbers, whole-number search
  checks.py     grounding and accounting identities
  excel.py      the workbook and the peer snapshot
  evaluate.py   scoring against gold labels
  site.py       data for the showcase site
web/            the showcase site (static, Firebase Hosting)
tests/          unit and end-to-end tests, a fictional sample report
```

## Built with

Python, pypdfium2, Pydantic, httpx, openpyxl, Rich. Gemini by default, Claude optional. Built by
[Joaquin Rodriguez](https://linkedin.com/in/joaquin-codes) with Claude Code as pair programmer.

MIT licensed. Figures come from companies' published annual reports and may contain extraction
errors; not investment advice.
