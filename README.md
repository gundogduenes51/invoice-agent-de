# invoice-agent-de

Document agent for German invoices: extracts EN 16931 fields from PDF invoices,
checks them with deterministic rules and is evaluated against the XML embedded
in real ZUGFeRD / Factur-X invoices.

> Work in progress. The results table comes here once the eval runs.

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
