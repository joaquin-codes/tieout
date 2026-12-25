# Design notes

Tieout turns an annual report PDF into a small, verified set of figures. The interesting part
is not getting a model to read a table. It is knowing, without a human re-checking everything,
which figures you can trust.

## Pipeline

```
PDF ──► pages ──► locate ──► extract ──► tie out ──┬──► Excel / JSON
         (text)   (score     (forced     (ground +  │
                   pages)     tool call)  identities)│
                                   ▲                 │ problems found
                                   └──── repair ◄────┘ (one round)
```

| Step | Module | Deterministic? |
|---|---|---|
| Read text per page | `pdf.py` (pypdfium2) | yes |
| Find the three statements | `locate.py` | yes |
| Copy figures off the pages | `extract.py` + `providers/` | no (the model) |
| Parse, scale, check | `numbers.py`, `checks.py` | yes |
| Write the workbook | `excel.py` | yes |
| Score against gold labels | `evaluate.py` | yes |

## Decisions and trade-offs

**The model copies, the code computes.** The tool schema asks for every figure as the exact
string printed (`"(842.1)"`, `"2,339,288"`) plus the row label and page. The model never
converts units, flips signs or derives a value. Parsing and arithmetic live in `numbers.py`,
which is unit tested. This turns the model's job into transcription, which it is very good at,
and makes every mistake checkable: a transcribed string either is on the page or it isn't.

**Grounding is a string search, not a second model.** Each figure must occur on its cited page
as a whole number (so `566.4` inside `4,566.4` does not count). Sign style is ignored and
stray spaces from PDF text extraction are tolerated. It is cheap, exact and explainable,
which matters more here than cleverness.

**Accounting identities catch what grounding can't.** A figure can be on the page and still be
the wrong row. Assets = equity + current liabilities + non-current liabilities, profit before
tax + tax = profit after tax and revenue - cost of sales = gross profit catch most row
mix-ups. Tolerances come from the printed precision (two units of the last printed digit, or
0.15% of the total), because rounded figures rarely add up exactly.

**Retrieval is a scoring function, not embeddings.** Primary statements have strong, boring
signals: a title at the top of the page, a dense block of two-column figures, a known set of
line items. Tables of contents, key-figure pages, notes and long prose pages are penalised.
The locator explains each pick, follows a statement onto a second page when it continues
there, and keeps prompts at about six pages instead of three hundred.

**One repair round, then flag.** When the tie-out fails, the model gets the exact problems and
one more attempt. The better attempt (fewer problems) wins. More rounds rarely help and make
cost unpredictable; anything still wrong is marked "review" in Excel rather than hidden.

**Plain REST instead of SDKs.** Both providers are ~100 lines over `httpx`, with retries that
respect `Retry-After` and Gemini's `retryDelay`. The request bodies are visible, testable with
`httpx.MockTransport`, and don't break when an SDK changes. Gemini gets an OpenAPI-style schema
(`nullable`), Anthropic gets JSON Schema (`type: [..., "null"]`); `schema.py` generates both
from one definition.

**Recordings make evals reproducible.** `--record` saves every model answer; `--replay` serves
them back without a network or key. Recordings are keyed by provider, model, the PDF's SHA-256,
the attempt number and `PROMPT_VERSION`, not by prompt text, so a whitespace change in text
extraction doesn't silently invalidate them, while a deliberate prompt change does. Only the
pages the model saw are cached (`evals/cache/`), so CI re-runs the whole pipeline except PDF
parsing on every commit and fails if accuracy drops below 95%.

**Exact match or wrong.** The eval compares each figure to a hand-checked value to the last
printed digit (after converting both to millions). Nulls count: a model that invents a gross
profit line for a report that doesn't print one is penalised as a hallucination.

## Limits

- Text PDFs only. Scanned reports need OCR first.
- Fifteen headline lines, two years. Segment data, notes and multi-year tables are out of scope.
- Statements that run over more than two pages are cut at two.
- The gold set is four reports. It proves the method, not coverage.

## Next

- Use the ESEF (iXBRL) filings that EU-listed companies publish as automatic gold labels, so the
  eval set can grow to hundreds of reports without hand labelling.
- Field-level confidence from agreement between two providers.
- A "map to my template" step: write into an existing model's input sheet instead of a new workbook.
