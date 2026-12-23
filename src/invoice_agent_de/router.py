"""Decide where the data of a PDF comes from: embedded XML or the model.

The XML costs nothing and cannot be misread, so it is used whenever it holds a
complete invoice. It is still compared with the page, because some PDFs carry an
XML that says something else than what a human reads.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from .gold import extract_xml, parse_cii
from .ingest import pdf_text
from .repair import amount_on_page, iban_on_page
from .schema import Invoice


@dataclass
class Route:
    source: Literal["xml", "llm"]
    invoice: Invoice | None = None  # only filled for "xml"
    reason: str = ""  # why the model has to read the page
    conflicts: list[str] = field(default_factory=list)  # XML and page disagree

    @property
    def needs_review(self) -> bool:
        return bool(self.conflicts)


def _on_page(value: str, page: str) -> bool:
    """Whitespace is ignored: some text layers split a number ("4 71102")."""
    return re.sub(r"\s", "", value) in re.sub(r"\s", "", page)


def find_conflicts(inv: Invoice, page: str) -> list[str]:
    conflicts = []
    if not _on_page(inv.invoice_number, page):
        conflicts.append(f"invoice number {inv.invoice_number} is not on the page")
    if not amount_on_page(inv.gross_total, page):
        conflicts.append(f"gross total {inv.gross_total} is not on the page")
    # Another IBAN on the page can mean a manipulated invoice.
    if inv.iban and not iban_on_page(inv.iban, page):
        conflicts.append(f"IBAN {inv.iban} is not on the page")
    return conflicts


def route(xml: bytes | None, page: str) -> Route:
    if xml is None:
        return Route("llm", reason="no embedded XML")
    try:
        # fix=False: the corrections in parse_cii exist for the gold labels only.
        inv = parse_cii(xml, fix=False)
    except Exception as exc:  # noqa: BLE001 - whatever is broken, the page can still be read
        return Route("llm", reason=f"unreadable XML ({type(exc).__name__})")
    if inv.invoice_number is None or inv.gross_total is None:
        return Route("llm", reason="XML without invoice number or gross total")
    if not inv.lines:
        return Route("llm", reason="XML without invoice lines")
    return Route("xml", inv, conflicts=find_conflicts(inv, page))


def route_pdf(path: Path) -> tuple[Route, str]:
    """Return the route and the page text, which the model needs for "llm"."""
    page, _ = pdf_text(path)
    try:
        xml = extract_xml(path.read_bytes())
    except Exception:  # noqa: BLE001 - facturx raises many types if there is no XML
        xml = None
    return route(xml, page), page
