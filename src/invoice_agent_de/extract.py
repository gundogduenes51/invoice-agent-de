"""LLM extraction: visible invoice text -> EN 16931 fields.

The model fills a flat, string-typed schema (structured output). Amounts and
dates are parsed into Decimal/date by our own code afterwards, so formatting
quirks never break the request and arithmetic never happens inside the LLM.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Protocol

from pydantic import BaseModel, Field

from .schema import Invoice, LineItem
from .units import to_unit_code

SYSTEM_PROMPT = """You extract data from German business invoices (Rechnungen, Gutschriften).
You receive the text layer of a PDF; columns may be spread out by whitespace.

Rules:
- Copy identifiers (invoice number, VAT ID, IBAN) exactly as printed, without inventing characters.
- Amounts: plain decimal with a dot, no thousands separator, no currency sign ("1.234,50 EUR" -> "1234.50"). Credit notes keep the sign printed on the document.
- Dates: ISO format YYYY-MM-DD.
- allowance_total and charge_total are the document level discounts (Abschläge, Rabatte) and charges (Zuschläge, Versandkosten) that lead from the sum of the lines to net_total. Give each as a positive number even if a discount is printed with a minus. Leave out discounts already inside a line amount and cash discount (Skonto); null if there are none.
- vat_total is the total VAT of the invoice, not one VAT category.
- seller_vat_id is the USt-IdNr (e.g. DE123456789), not the Steuernummer.
- type_code: 380 for an invoice, 381 for a credit note (Gutschrift), 384 for a corrected invoice; otherwise the UNTDID 1001 code that fits.
- unit_code: UN/ECE Recommendation 20 code (H87 piece, C62 unit, HUR hour, KGM kilogram, MTR metre, LTR litre, DAY day, XPP package) when the unit is clear.
- iban is the seller's account, never the buyer's. On a direct debit (Lastschrift), the account the money is collected from ("von Ihrem Konto", "Käufer-IBAN") is the buyer's: ignore it. Return the seller's IBAN if it is printed too, otherwise null. On a credit note (Gutschrift), return the account that receives the refund.
- If a field is not on the document, return null. Never guess."""


REPAIR_PROMPT = """{page}

This is an earlier extraction of the same invoice:
<earlier_extraction>
{previous}
</earlier_extraction>

Automatic checks failed:
{alarms}

Read the document again and return the complete, corrected extraction.
- Only use values printed in the document. Never calculate or invent a number to make a check pass.
- On credit notes and corrected invoices, signs can be reversed. There, allowance_total and charge_total may be negative, even though they are normally positive.
- If the document itself does not add up, return what is printed."""


class ExtractedLine(BaseModel):
    name: str | None = Field(description="Item name")
    quantity: str | None = Field(description="Invoiced quantity")
    unit_code: str | None = Field(description="UN/ECE Rec 20 unit code")
    net_unit_price: str | None = Field(description="Net price per unit")
    net_amount: str | None = Field(description="Line net amount")
    vat_rate: str | None = Field(description="VAT rate in percent, e.g. 19")


class ExtractedInvoice(BaseModel):
    invoice_number: str | None
    issue_date: str | None
    type_code: str | None
    currency: str | None = Field(description="ISO 4217, e.g. EUR")
    due_date: str | None
    seller_name: str | None
    seller_vat_id: str | None
    buyer_name: str | None
    iban: str | None
    allowance_total: str | None = Field(
        description="Sum of document level discounts, null if none"
    )
    charge_total: str | None = Field(
        description="Sum of document level charges, null if none"
    )
    net_total: str | None = Field(description="Total without VAT")
    vat_total: str | None = Field(description="Total VAT amount")
    gross_total: str | None = Field(description="Total including VAT")
    amount_due: str | None = Field(description="Amount due for payment")
    lines: list[ExtractedLine]


@dataclass
class Usage:
    model: str
    input_tokens: int
    output_tokens: int
    latency_s: float
    cost_usd: float


@dataclass
class Extraction:
    invoice: Invoice
    raw: ExtractedInvoice | None
    usage: Usage
    error: str | None = None


class Extractor(Protocol):
    name: str

    def extract(self, text: str) -> Extraction: ...


def compact(text: str) -> str:
    """Shrink layout whitespace (~half the tokens) but keep a visible column gap."""
    text = re.sub(r"[ \t]{3,}", "   ", text)
    return "\n".join(line.rstrip() for line in text.splitlines())


# ---------------------------------------------------------------- conversion


def _dec(v: str | None) -> Decimal | None:
    if v is None:
        return None
    s = v.strip().replace(" ", "").replace("\u00a0", "")
    for sym in ("EUR", "€", "%"):
        s = s.replace(sym, "")
    # "2 Stk" or "4,5 Std.": the number is right, only the unit does not belong here.
    if m := re.fullmatch(r"([+-]?[0-9][0-9.,]*?)[A-Za-zÄÖÜäöüß²³]+\.?", s):
        s = m.group(1)
    # Tolerate German formatting if the model ignored the instruction.
    if "," in s and "." in s:
        s = (
            s.replace(".", "").replace(",", ".")
            if s.rfind(",") > s.rfind(".")
            else s.replace(",", "")
        )
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _date(v: str | None) -> date | None:
    if not v:
        return None
    try:
        return date.fromisoformat(v.strip()[:10])
    except ValueError:
        return None


def to_invoice(x: ExtractedInvoice) -> Invoice:
    return Invoice(
        invoice_number=x.invoice_number,
        issue_date=_date(x.issue_date),
        type_code=x.type_code,
        currency=x.currency,
        due_date=_date(x.due_date),
        seller_name=x.seller_name,
        seller_vat_id=x.seller_vat_id,
        buyer_name=x.buyer_name,
        iban=x.iban.replace(" ", "").upper() if x.iban else None,
        allowance_total=_dec(x.allowance_total) or None,
        charge_total=_dec(x.charge_total) or None,
        net_total=_dec(x.net_total),
        vat_total=_dec(x.vat_total),
        gross_total=_dec(x.gross_total),
        amount_due=_dec(x.amount_due),
        lines=[
            LineItem(
                name=line.name,
                quantity=_dec(line.quantity),
                unit_code=to_unit_code(line.unit_code),
                net_unit_price=_dec(line.net_unit_price),
                net_amount=_dec(line.net_amount),
                vat_rate=_dec(line.vat_rate),
            )
            for line in x.lines
        ],
    )


# ---------------------------------------------------------------- Claude

# USD per 1M tokens (input, output), Claude API list prices for prompts up to 100K tokens.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
}

ALIASES = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5"}


def page_prompt(text: str) -> str:
    return f"<invoice_text>\n{compact(text)}\n</invoice_text>"


def repair_prompt(text: str, previous: Invoice, alarms: list[str]) -> str:
    return REPAIR_PROMPT.format(
        page=page_prompt(text),
        previous=previous.model_dump_json(indent=1),
        alarms="\n".join(f"- {a}" for a in alarms),
    )


class ClaudeExtractor:
    def __init__(self, model: str, effort: str = "medium", client=None):
        import anthropic

        self.model = ALIASES.get(model, model)
        self.effort = effort
        self.name = f"{self.model}@{effort}"
        self.client = client or anthropic.Anthropic()

    def _call(self, prompt: str):
        kwargs = {
            "model": self.model,
            "max_tokens": 16000,
            "system": SYSTEM_PROMPT,
            "messages": [{"role": "user", "content": prompt}],
            "output_format": ExtractedInvoice,
            "output_config": {"effort": self.effort},
        }
        if self.model == "claude-sonnet-5-5":
            # Server-side fallback if a safety classifier declines (Haiku has none).
            return self.client.beta.messages.parse(
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs
            )
        return self.client.messages.parse(**kwargs)

    def extract(self, text: str) -> Extraction:
        return self._run(page_prompt(text))

    def repair(self, text: str, previous: Invoice, alarms: list[str]) -> Extraction:
        """Second look: the page again, the earlier answer and the failed checks."""
        return self._run(repair_prompt(text, previous, alarms))

    def _run(self, prompt: str) -> Extraction:
        start = time.perf_counter()
        response = self._call(prompt)
        latency = time.perf_counter() - start
        u = response.usage
        p_in, p_out = PRICES.get(self.model, (0.0, 0.0))
        usage = Usage(
            model=response.model,
            input_tokens=u.input_tokens,
            output_tokens=u.output_tokens,
            latency_s=latency,
            cost_usd=(u.input_tokens * p_in + u.output_tokens * p_out) / 1_000_000,
        )
        if response.stop_reason == "refusal":
            return Extraction(Invoice(), None, usage, error="refusal")
        if response.stop_reason == "max_tokens":
            return Extraction(Invoice(), None, usage, error="max_tokens")
        raw = response.parsed_output
        if raw is None:
            return Extraction(Invoice(), None, usage, error="no_parsed_output")
        return Extraction(to_invoice(raw), raw, usage)
