# Design

How each step decides, and what it cannot do. Short version: [README](../README.md).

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

## Invoices to private customers

Two rules for model answers, both in `consumer.py` and both without a model call:

- **Line prices with VAT:** shops print them this way, but the schema wants net amounts. The lines are only converted if the invoice proves it: they add up to the gross total, and after the conversion to the net total. Otherwise nothing changes and the line sum check sends the invoice to a human.
- **Several invoices in one PDF:** more than one labelled invoice number on the pages means "needs review", because only one invoice is read. Numbers printed without a label are not found.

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
| Known seller, IBAN not seen before (not on credit notes, where the IBAN is the customer's) | needs review |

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
