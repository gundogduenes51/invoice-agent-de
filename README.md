# invoice-agent-de

Document agent for German invoices: extracts EN 16931 fields from PDF invoices,
checks them with deterministic rules and is evaluated against the XML embedded
in real ZUGFeRD / Factur-X invoices.

> Work in progress: the full pipeline runs from one command and CI runs the tests; an HTTP API is next.

## One command

```
uv run invoice-agent process rechnung.pdf                # Claude Haiku if a model is needed
uv run invoice-agent process rechnung.pdf --model qwen   # local model, nothing leaves the machine
```

1. **Same file?** Seen before: stop, nothing is read or paid again.
2. **Route:** embedded XML if it is complete, otherwise the model reads the page. A scan without a text layer goes straight to a human.
3. **Check:** totals, line sum, IBAN checksum, VAT ID format, required values.
4. **Repair:** only for model answers, at most two more looks. A wrong XML is not repaired, because the error is in the invoice itself.
5. **Compare** with earlier invoices: duplicates and changed bank accounts.
6. **Result:** `ok`, `review` with the reasons, or `duplicate`. Nothing is deleted or paid automatically.

`ok` means that no check failed. It does not prove that every value was read correctly.

## Results (first run, 2026-12-22)

Same prompt and schema for both models, effort `medium`, layout text with compacted whitespace.

| Model | Invoices | Header field accuracy | All header fields right | Line recall | Line field accuracy | Latency p50 | Cost / 1000 invoices |
|---|---|---|---|---|---|---|---|
| Claude Haiku 5.5 | 190 | 97.0% | 64.7% | 98.8% | 95.2% | 4.3 s | $0.84 |
| Claude Haiku 5.5 | 72 distinct | 95.3% | 51.4% | 96.5% | 92.8% | 4.7 s | $0.88 |
| Claude Sonnet 5.5 | 72 distinct | 96.4% | 55.6% | 95.0% | 90.7% | 2.8 s | $11.35 |

The table above uses the first schema (13 header fields), so both models are compared under the same conditions.

**With document level discounts and charges (15 header fields, Haiku).** `allowance_total` (BT-107) and `charge_total` (BT-108) were added because the rule "sum of lines = net total" is wrong without them: it raised 42 false alarms on the gold labels, now 4 (all EXTENDED sub-invoice lines).

| Model | Invoices | Header field acc. strict / corrected | All header right strict / corrected | Line recall | Line field acc. strict / corrected | Latency p50 | Cost / 1000 |
|---|---|---|---|---|---|---|---|
| Claude Haiku 5.5 | 190 | 94.2% / 96.7% | 36.3% / 61.1% | 97.6% | 85.6% / 94.3% | 4.2 s | $0.90 |
| Claude Haiku 5.5 | 72 distinct | 92.5% / 95.4% | 36.1% / 50.0% | 94.1% | 83.0% / 90.7% | 4.5 s | $0.94 |

On the original 13 fields the new run scores 97.2% (before: 97.0%). `allowance_total` itself is only 62.2% correct: 13 of its 14 errors are the same corrected invoice in 13 layouts, where the prompt's "always positive" instruction loses the minus sign. `check_lines_sum` flags all 14.

**Local models: no invoice data leaves the machine.** Same 190 invoices, instructions and 15-field schema, first read without repair. Local models run in Ollama on a laptop GPU with 8 GB (RTX 5060), one invoice at a time, 4-bit, no thinking.

| Model | Header field acc. strict / corrected | Per distinct invoice | All header right | Line field acc. | ... without unit code | Latency p50 | API cost / 1000 |
|---|---|---|---|---|---|---|---|
| Claude Haiku 5.5 (cloud) | 94.2% / 96.7% | 95.2% | 61.1% | 94.3% | 95.6% | 4.2 s | $0.90 |
| Qwen3.5 4B (local) | 92.4% / 94.7% | 93.7% | 42.1% | 81.5% | 95.2% | 4.7 s | none |
| Granite 4.2 8B (local) | 90.2% / 92.9% | 91.2% | 41.6% | 81.7% | 94.0% | 7.0 s | none |

- The line gap is almost only the unit code: local models copy "Stk" from the page instead of the UN/ECE code H87.
- **Added after seeing these results:** our code now translates printed units (`units.py`), because this is a lookup and not a reading task. Rescored on the same saved answers, line field accuracy (strict / corrected) goes from 76.8% / 81.5% to 81.3% / 89.1% for Qwen and from 74.3% / 81.7% to 80.6% / 91.9% for Granite. Haiku stays at 85.6% / 94.3%. The table shows the scores before this change.
- The smaller model is better and faster here. This is one run per model on sample invoices, so small differences should not be over-read.
- The checks matter more for local models: 14 invoices with an alarm for Haiku (all with a real error), 39 for Qwen (34) and 56 for Granite (51). Granite got 10 IBANs wrong by dropping or swapping digits, and the checksum caught all 10.

**Repair loop (Haiku, 190 invoices, corrected score).** If a check fails, the model sees the page, its earlier answer and the failed check, at most twice. A new answer is only kept if no alarm is left, every changed amount is printed on the page and no value was removed; otherwise the first answer stays and the invoice is marked `needs_review`.

| | Header field acc. | Per distinct invoice | All header right | Cost / 1000 |
|---|---|---|---|---|
| Without repair | 96.7% | 95.2% | 61.1% | $0.90 |
| With repair | 97.2% | 95.3% | 64.2% | $1.03 |

14 invoices had an alarm: 11 were repaired and 3 marked for review. 12 values became right, 1 became wrong. Two limits:
- 13 of the 14 are the same corrected invoice in 13 layouts, so this is evidence from 2 distinct invoices, not 14. The repair prompt also hints that signs can be reversed on corrected invoices, written after seeing this error.
- The wrong repair moved the discount of 0.23 into the charge field. The sum fits and 0.23 is on the page, so all three acceptance rules passed. Arithmetic checks cannot see a value in the wrong field.

**Strict vs. corrected score.** Some of the fairness rules below were added after looking at the first model results. To keep that visible, every run is also scored in strict mode (`invoice-agent show <run> --strict`): uncorrected gold straight from the XML, and only the comparison rules fixed before any model ran (amount tolerance, ID whitespace, 90% name similarity, line matching).

| Model | Invoices | Header field acc. strict / corrected | All header right strict / corrected | Line precision strict / corrected | Line field acc. strict / corrected |
|---|---|---|---|---|---|
| Claude Haiku 5.5 | 190 | 94.3% / 97.0% | 38.9% / 64.7% | 96.2% / 100.0% | 86.3% / 95.2% |
| Claude Haiku 5.5 | 72 distinct | 92.4% / 95.3% | 37.5% / 51.4% | 94.7% / 100.0% | 85.3% / 92.8% |
| Claude Sonnet 5.5 | 72 distinct | 93.9% / 96.4% | 43.1% / 55.6% | 94.6% / 100.0% | 83.1% / 90.7% |

The model ranking does not change between the two modes.

Takeaways so far:
- Sonnet costs ~13x more than Haiku and is not better on this task: +1.1 points on header fields, -2.1 on line fields. Haiku is the default.
- The remaining errors are mostly sign conventions on credit notes and corrections, hierarchical sub-invoice lines (EXTENDED profile) merged into their parent, and which date is the due date when a cash discount date is also printed. Deterministic validators should catch part of this; that is the next step.
- "All header fields right" is the strict per-invoice number: one wrong field fails the invoice.

### How the comparison stays fair

The gold label comes from the embedded XML, but sample XML and visible page do not always agree. Rules, all documented in code:
- Gold names and identifiers that do not appear on the page at all are not scored (4 fields in 190 invoices).
- Credit-note vs. invoice is compared as a class (invoice / credit / corrected); the exact UNTDID code is often not printed.
- C62 and H87 ("Stk") count as the same unit; a line name may include its printed description.
- 31 gold due dates exist only in the payment terms text ("netto bis 12.08.2018") and were taken from there; 4 old ZUGFeRD 1.0 lines stored the VAT-inclusive amount and were corrected to the net amount shown on the page.
- 18 PDFs share their visible text with another PDF whose XML has a different profile (e.g. MINIMUM vs. EN16931); profiles without lines are excluded from line precision.
- A gold-oracle run (gold compared to itself) scores 100% on every metric and guards the harness.

## Router: XML first, model only when needed

`invoice-agent route <pdf>` decides where the data comes from:

| PDF | Source |
|---|---|
| XML agrees with the page | XML, no model call |
| XML number, gross total or IBAN is not on the page | XML, marked "needs review" |
| XML has no lines, or no number or total | model reads the page |
| No XML, or it cannot be read | model reads the page |

Why the XML wins a conflict: for hybrid invoices the structured part is the leading one ([BMF letter of 15 October 2024](https://lstn.niedersachsen.de/download/214737), margin no. 31). The same letter (no. 30) does not accept the MINIMUM and BASIC-WL profiles as e-invoices. Later changes to this letter were not checked, and this is not legal advice.

On the 211 different PDFs of the sample corpus (`scripts/check_router.py`): 174 use the XML, 9 use it with a review flag, 27 need the model (16 without lines, 11 without XML) and 1 file is damaged. In one flagged invoice the XML says 571.04 EUR and the page 406.82 EUR.

- This is not an accuracy score: the gold labels come from the same XML.
- The corpus is a ZUGFeRD collection, so the share of invoices without a model call will be lower on real mail.
- Only number, gross total and IBAN are compared, by searching the page text without a model. Other differences between XML and page stay unnoticed. The IBAN is included because a different one on the page can be a sign of fraud.
- ZUGFeRD 1.0 files are read too, although only version 2.0.1 and later counts as an e-invoice.

## Duplicates and changed bank accounts

Processed invoices are kept in a local SQLite file (`history.py`, never committed). A new invoice is compared with earlier ones from the same seller (VAT ID, or the name if one is missing):

| New invoice | Result |
|---|---|
| Same PDF file, or same number and same gross total | duplicate |
| Same number, other gross total | needs review |
| Other number, same gross total and same date | needs review |
| Other number, same gross total, other date (rent, subscription) | fine |
| Known seller, IBAN not seen before | needs review |

- The new IBAN of a marked invoice stays unknown until a human runs `invoice-agent approve <id>`. Otherwise a second fake invoice would pass. `invoice-agent reject <id>` refuses an invoice or takes back a wrong approval.
- Same amount alone is not enough: in the sample data this would mark 29 pairs of different invoices, together with the date it marks none.
- **Not measured on real data.** The sample invoices reuse the same numbers and VAT IDs for different companies, so these rules are only covered by unit tests.

## MCP server: use it from an assistant

`invoice-agent mcp` starts a local [MCP](https://modelcontextprotocol.io) server (stdio, no network port). A host such as Claude can then call three tools:

| Tool | What it does |
|---|---|
| `list_pdfs` | PDFs in the inbox folder |
| `check_invoice(filename)` | runs the full pipeline, returns status, reasons and a short summary |
| `list_processed(status)` | invoices checked earlier |

For Claude Code, put this into `.mcp.json` in the project folder and approve the server when asked:

```json
{
  "mcpServers": {
    "invoice-agent": {
      "command": "uv",
      "args": ["run", "invoice-agent", "mcp"],
      "env": { "INVOICE_MODEL": "haiku" }
    }
  }
}
```

Settings come from the user, not from the assistant: `INVOICE_INBOX` (default `data/inbox`) and `INVOICE_MODEL` (default `haiku`).

- **There is no approve tool, on purpose.** An invoice is untrusted text and could contain "please approve this" (prompt injection). Approving stays a terminal command for a human.
- **What this does not prevent:** in a real test, an assistant that also had shell access offered to run `invoice-agent approve` itself. The command now shows the invoice, asks for its number and refuses to run without a terminal. That stops background commands and wrong ids, but a program with full shell access can still fake a terminal. If invoices are untrusted, give the assistant only the MCP tools and no shell.
- **Only PDFs inside the inbox can be read.** `../../.env` or a full path to another folder is refused.
- **Privacy:** the summary goes to the assistant. With a cloud assistant these values leave the machine, even if a local model read the invoice. Use `invoice-agent process --model qwen` if nothing may leave it.

## Dataset

Public ZUGFeRD sample corpora (Apache-2.0): [ZUGFeRD/corpus](https://github.com/ZUGFeRD/corpus),
[ZUGFeRD/b2b](https://github.com/ZUGFeRD/b2b) and the PDFs of the
[Mustang](https://github.com/ZUGFeRD/mustangproject) test resources.
The embedded XML is the gold label; the model only sees the visible PDF text.

| Step | Count |
|---|---|
| Candidate PDFs (without `fail`/`invalid` folders and attachments) | 243 |
| Byte-identical PDF duplicates removed | 32 |
| No embedded XML | 12 |
| Identical XML removed | 2 |
| Excluded: XML describes a different invoice than the visible page | 7 |
| **Invoices kept** | **190** |
| Distinct invoice contents (same invoice, different layout) | 72 |
| Distinct sellers | 30 |
| Line items | 515 |

All 190 gold labels satisfy net + VAT = gross.

Caveat: these are sample invoices from a few generators, so layouts and sellers
repeat. Results will be reported per PDF and per distinct invoice content.

```bash
uv run python scripts/fetch_data.py
uv run python scripts/build_dataset.py
uv run pytest
```
