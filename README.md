# invoice-agent-de

[![CI](https://github.com/gundogduenes51/invoice-agent-de/actions/workflows/ci.yml/badge.svg)](https://github.com/gundogduenes51/invoice-agent-de/actions/workflows/ci.yml)

Reads German PDF invoices, checks them and tells you which ones a human should look at.

- **Uses a model only when needed.** If the PDF contains e-invoice XML (ZUGFeRD / Factur-X), that is used. Otherwise Claude or a local model reads the page.
- **Does not trust the model.** Plain code checks totals, IBAN and VAT ID, and finds duplicates and changed bank accounts.
- **Measured, not guessed.** Four models were scored against the XML embedded in public sample invoices.

## How it works

```mermaid
flowchart TD
    A[PDF] --> B{Seen before?}
    B -- yes --> D[duplicate]
    B -- no --> C{Complete XML inside?}
    C -- yes --> E[Read XML, compare with page]
    C -- no --> F[Model reads page]
    F --> G[Check, repair at most twice]
    E --> H[Check]
    G --> I[Compare with earlier invoices]
    H --> I
    I --> J[ok / review with reasons / duplicate]
```

Nothing is paid, deleted or approved automatically. Details and trade-offs: [docs/design.md](docs/design.md).

## Results

First read without repair, on the same 70 distinct invoices, 15 header fields each:

| Model | Header fields right | Line fields right | Median time | API cost per 1000 |
|---|---|---|---|---|
| Claude Sonnet 5.5 | 97.5% | 91.3% | 2.5 s | $12.22 |
| **Claude Haiku 5.5 (default)** | 96.5% | 90.9% | 4.5 s | $0.94 |
| Qwen3.5 4B, local | 95.1% | 89.7% | 5.3 s | none |
| Granite 4.2 8B, local | 93.0% | 90.8% | 7.8 s | none |

- Sonnet costs 13 times more than Haiku, and its whole lead is one field: the buyer name on sample files of one project.
- The local models ran on a laptop GPU with 8 GB. No invoice data leaves the machine.
- Granite got 10 IBANs wrong in 190 invoices. The checksum caught all 10.

These scores use labels corrected where the XML and the page disagree. Without any correction all models score about 4 points lower on header fields. Both scores, all rules and the dataset: [docs/evaluation.md](docs/evaluation.md).

**Held-out test.** The prompt and rules were developed on the invoices above. So I ran the unchanged system once on [40 other German invoices](https://github.com/normapi-com/xrechnung-zugferd-examples) it had never seen:

| Model | Header fields right | Line fields right |
|---|---|---|
| Claude Sonnet 5.5 | 99.8% | 98.4% |
| Claude Haiku 5.5 | 99.8% | 97.6% |
| Qwen3.5 4B, local | 98.3% | 85.3% |
| Granite 4.2 8B, local | 92.4% | 92.8% |

These invoices are cleaner and share one layout, so the higher scores do not mean the system got better. The test also found a real error: on direct debits, all four models took the customer's IBAN for the seller's. After a prompt fix, Haiku no longer does this (5 invoices before, 0 after, both sets), and its header score stays within run-to-run noise (99.8% here, 96.2% on the first set). [Details](docs/evaluation.md#held-out-test-40-new-invoices-2026-12-23).

**Real invoices.** I also tried 10 of my own invoices from 10 different sellers. They are private and not in this repository.

| Model | Wrong header fields | Line fields right, first try | With the two new rules |
|---|---|---|---|
| Claude Haiku 5.5 | 0 | 58 of 66 | 60 of 66 |
| Qwen3.5 4B, local | 9 | 49 of 66 | 59 of 66 |

- All 5 invoices with a wrong header field were marked for a human.
- One PDF contained three invoices, and both models read only the first. With Qwen it passed as `ok`. A better model did not fix this, a simple check did.
- Shops print line prices with VAT. The code now converts them to net if the totals prove it.

This is a small test, and the last column is not unbiased, because the rules were written after seeing these invoices. [Details](docs/evaluation.md#real-invoices-2026-12-23).

## Try it

You need [uv](https://docs.astral.sh/uv/) and git. The sample invoices are about 225 MB.

```bash
uv sync
uv run python scripts/fetch_data.py
uv run invoice-agent process data/raw/b2b/FX/EN16931_Einfach.pdf
```

This invoice contains XML, so it needs no API key. For PDFs without XML, choose one:

- **Claude:** copy `.env.example` to `.env` and add your API key.
- **Local:** install [Ollama](https://ollama.com), run `ollama pull qwen3.5:4b` and add `--model qwen`.

| Command | What it does |
|---|---|
| `invoice-agent process <pdf>` | full run for one invoice |
| `invoice-agent history` | invoices processed so far |
| `invoice-agent approve <id>` / `reject <id>` | human decision on a marked invoice |
| `invoice-agent mcp` | MCP server, so an assistant such as Claude can check invoices |

The MCP server has no approve tool on purpose: an invoice could contain hidden text like "please approve this". An assistant that also has shell access can still get around this, see [docs/design.md](docs/design.md#mcp-server-use-it-from-an-assistant).

## Limits

- Almost all test invoices are public samples from a few generators. Only 10 are real, and those are from shops and services, not from company mail. Each model ran once.
- If a page shows line prices only with VAT, Haiku can leave the net amounts empty. The line check is then skipped and the invoice can still be `ok`.
- Scans without a text layer are not read. They go to a human.
- `ok` means that no check failed, not that every value is right.
- The duplicate rules are covered by unit tests only, because the samples reuse invoice numbers.

## Built with

Python, Pydantic, Anthropic API with structured outputs, Ollama, MCP, SQLite, pytest, GitHub Actions.

## License

[MIT](LICENSE). The sample invoices are downloaded separately and have their own license (Apache-2.0).
