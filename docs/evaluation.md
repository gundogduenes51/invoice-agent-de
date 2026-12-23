# Evaluation

All measurements, the scoring rules and the dataset. Short version: [README](../README.md).

## Results: four models on the same 70 invoices (2026-12-23)

One PDF per distinct invoice, 15 header fields, same instructions and schema, first read without repair. Strict / corrected score, explained below.

| Model | Header field acc. | All header right | Line recall | Line field acc. | Latency p50 | API cost / 1000 |
|---|---|---|---|---|---|---|
| Claude Sonnet 5.5 | 93.6% / 97.5% | 42.9% / 58.6% | 95.0% | 83.2% / 91.3% | 2.5 s | $12.22 |
| Claude Haiku 5.5 | 92.6% / 96.5% | 35.7% / 51.4% | 94.0% | 83.1% / 90.9% | 4.5 s | $0.94 |
| Qwen3.5 4B (local) | 91.1% / 95.1% | 20.0% / 31.4% | 99.5% | 82.6% / 89.7% | 5.3 s | none |
| Granite 4.2 8B (local) | 88.9% / 93.0% | 17.1% / 28.6% | 100.0% | 80.2% / 90.8% | 7.8 s | none |

- **Sonnet's lead over Haiku is one field.** Without the buyer name both get 779 of 799 header values right. Haiku misses the buyer name on 10 invoices, all from the sample files of one project (Mustang).
- Sonnet costs 13 times more, so Haiku stays the default. The header gap is 1.0 point (95% interval over invoices: 0.1 to 1.8). The invoices come from few generators, so the real uncertainty is larger.
- Qwen was the best local model: 2.4 points behind Sonnet, and no invoice data leaves the machine.
- One run per model. `scripts/compare_models.py` rebuilds this table from saved answers.

**Four labels were corrected after earlier runs.** In 4 PDFs (3 invoices) the XML shows other dates or amounts than the page, so the models were punished for reading correctly. They were found by one rule on all 190 labels (is the date or total printed on the page?), checked by hand and changed only in the corrected score. The older tables below were made before this. Rescored on all 190 invoices, the corrected header accuracy is 97.1% for Haiku (97.6% with repair), 95.2% for Qwen and 93.4% for Granite. The older tables also count 72 distinct invoices instead of 70, because two were spelled differently in the XML.

## Held-out test: 40 new invoices (2026-12-23)

Source: [normapi-com/xrechnung-zugferd-examples](https://github.com/normapi-com/xrechnung-zugferd-examples) (CC0, commit `9adfa51`), 40 different cases such as small business without VAT, reverse charge, credit notes, final invoices and one invoice with 45 lines. The system was frozen before the run (commit `518c53e`), the labels were checked against the pages before any model ran, and no label was changed. One run per model, first read without repair. Strict / corrected score.

| Model | Header field acc. | All header right | Line recall | Line field acc. | Latency p50 | Alarms |
|---|---|---|---|---|---|---|
| Claude Sonnet 5.5 | 99.0% / 99.8% | 85.0% / 95.0% | 100.0% | 87.0% / 98.4% | 2.6 s | 0 |
| Claude Haiku 5.5 | 99.0% / 99.8% | 85.0% / 95.0% | 100.0% | 86.2% / 97.6% | 3.5 s | 0 |
| Qwen3.5 4B (local) | 97.5% / 98.3% | 62.5% / 72.5% | 100.0% | 82.6% / 85.3% | 5.0 s | 3 |
| Granite 4.2 8B (local) | 91.7% / 92.4% | 25.0% / 27.5% | 100.0% | 83.4% / 92.8% | 7.0 s | 14 |

**Read with care.** All 40 come from one generator with one clean layout and invented companies. They are easier than the first set, so this shows that the prompt is not tied to the old samples, not that real mail reaches 99.8%.

What it found, not fixed at the time of this run:
- **Customer IBAN taken for the seller's.** On a SEPA direct debit the page shows the account that is charged. All four models returned it as the seller's IBAN. No check can see this, because the IBAN is valid and printed on the page. Values where the label is empty are not part of the accuracy score, so this error does not lower it.
- **Credit notes have the same problem in the pipeline.** The IBAN is the customer's account for the refund, but the history compares it with the seller's known accounts and asks for a review.
- **Local models mix up the two VAT IDs.** Qwen returned a wrong seller VAT ID on 6 invoices and Granite on 8. The format check passes, because the other VAT ID is valid too.
- Most line errors are the unit code. "pauschal" (LS) is missing in the unit table.

The full pipeline (`process`) read all 40 from the XML without a model: 35 ok, 5 review. Two of the five are the credit notes above. The other three are fictional companies that share a VAT ID.

### After the IBAN fixes (2026-12-23)

Two changes: the prompt now says whose account counts, and the history ignores the IBAN of credit notes (type 381). Only Haiku was run again, on both sets. These 40 invoices are no longer unseen for this version.

| Haiku 5.5, corrected score | Before | After |
|---|---|---|
| Invoices where the customer's IBAN was returned (both sets) | 5 | 0 |
| Seller IBANs right (where the label has one, both sets) | 117 of 117 | 117 of 117 |
| Header field acc., 40 held-out invoices | 99.8% | 99.8% |
| Header field acc., 70 distinct invoices | 96.5% (839 of 869) | 96.2% (836 of 869) |
| Pipeline on the 40 invoices, sent to review | 5 | 3 |

- The three header values lost on the 70 invoices are dates, a name and a type code, not IBANs. One run each, and the 95% interval of the difference includes zero (-1.0 to +0.1 points), so this is not a measured improvement or loss.
- **The first version of the prompt sentence was wrong.** It said "on a direct debit return null". That fixed the 5 cases but also dropped the seller's IBAN on a rent invoice that prints both accounts (3 copies). The total score went up at the same time, so only comparing invoice by invoice showed it.
- The accuracy score does not count a value the model returns where the label is empty. Four of these five errors were already in the first dataset and stayed unnoticed, although the report listed them as "hallucinated".
- The table of four models above still uses the old prompt, so that all models are compared under the same conditions.

## Real invoices (2026-12-23)

10 private invoices from 10 sellers (online shops, delivery, travel, software). None had usable XML. Only totals are published here.

- 9 invoices are scored. The tenth PDF contains three invoices, so it has no single right answer. The line items of one more invoice are left out, because its discounts can be read in several ways.
- There is no XML to compare with, so the right values were written from the pages with the help of an AI assistant, before looking at the errors. No second person has checked them.
- For paid invoices, the amount due may be the total, zero or empty.

| | Qwen3.5 4B, local | Claude Haiku 5.5 |
|---|---|---|
| Header fields right (empty where it should be empty counts as right) | 124 of 133 | 133 of 133 |
| Line fields right, before the new rules | 49 of 66 | 58 of 66 |
| Line fields right, with the new rules | 59 of 66 | 60 of 66 |
| Marked for a human, with the new rules | 7 of 10 | 1 of 10 |

What went wrong:

- **Line prices with VAT:** 14 of Qwen's 17 wrong line values were the price with VAT in a net field. Haiku did this on one invoice.
- **Three invoices in one PDF:** both models read only the first one. Qwen's answer passed every check that existed then.
- **Qwen only:** IBAN and VAT ID swapped (both format checks caught it), a pack size read as the quantity, a gross total taken as the net total.
- **Still open:** Qwen read a number in a product name as the quantity, and the invoice was `ok` because the sums still fit. Haiku left the net amounts empty on an invoice that shows only prices with VAT, also `ok`.

The two rules are described in [design.md](design.md#invoices-to-private-customers). They change nothing on the 230 sample invoices and cause no false alarm there.

## Earlier results (first run, 2026-12-22)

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
- The remaining errors are mostly sign conventions on credit notes and corrections, hierarchical sub-invoice lines (EXTENDED profile) merged into their parent, and which date is the due date when a cash discount date is also printed. The checks and the repair loop catch part of this.
- "All header fields right" is the strict per-invoice number: one wrong field fails the invoice.

### How the comparison stays fair

The gold label comes from the embedded XML, but sample XML and visible page do not always agree. Rules, all documented in code:
- Gold names and identifiers that do not appear on the page at all are not scored (4 fields in 190 invoices).
- Credit-note vs. invoice is compared as a class (invoice / credit / corrected); the exact UNTDID code is often not printed.
- C62 and H87 ("Stk") count as the same unit; a line name may include its printed description.
- 31 gold due dates exist only in the payment terms text ("netto bis 12.08.2018") and were taken from there; 4 old ZUGFeRD 1.0 lines stored the VAT-inclusive amount and were corrected to the net amount shown on the page.
- 18 PDFs share their visible text with another PDF whose XML has a different profile (e.g. MINIMUM vs. EN16931); profiles without lines are excluded from line precision.
- A gold-oracle run (gold compared to itself) scores 100% on every metric and guards the harness.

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
| Distinct invoices (the same invoice can have several layouts) | 70 |
| Distinct sellers | 30 |
| Line items | 515 |

All 190 gold labels satisfy net + VAT = gross.

Caveat: these are sample invoices from a few generators, so layouts and sellers
repeat. That is why the main table uses one PDF per distinct invoice.

```bash
uv run python scripts/fetch_data.py
uv run python scripts/build_dataset.py
uv run pytest
```
