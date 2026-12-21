"""Read the machine-readable XML embedded in a ZUGFeRD / Factur-X PDF.

This is the deterministic path of the pipeline (no LLM): when a valid XML is
present it is the source of truth. In the eval, the same parser produces the
gold labels the LLM output is compared against.

Supports UN/CEFACT CII as used by ZUGFeRD 2.x / Factur-X / XRechnung-CII and
the older ZUGFeRD 1.0 layout. Paths are matched by local element name so both
namespace sets work with one parser.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import facturx
from lxml import etree

from .schema import Invoice, LineItem


class NoEmbeddedXML(Exception):
    pass


def _xp(path: str) -> str:
    """'A/B' -> './*[local-name()="A"]/*[local-name()="B"]'; a leading '//' searches descendants."""
    prefix = ".//" if path.startswith("//") else "./"
    steps = path.lstrip("/").split("/")
    return prefix + "/".join(f'*[local-name()="{s}"]' for s in steps)


def _first(el: etree._Element | None, *paths: str) -> etree._Element | None:
    if el is None:
        return None
    for p in paths:
        found = el.xpath(_xp(p))
        if found:
            return found[0]
    return None


def _text(el: etree._Element | None, *paths: str) -> str | None:
    node = _first(el, *paths) if paths else el
    if node is None or node.text is None:
        return None
    value = " ".join(node.text.split())
    return value or None


def _dec(value: str | None) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def _date(el: etree._Element | None, *paths: str) -> date | None:
    value = _text(el, *paths)
    if not value:
        return None
    for fmt in ("%Y%m%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(
                value[:10] if "-" in value else value[:8], fmt
            ).date()
        except ValueError:
            continue
    return None


def extract_xml(pdf_bytes: bytes) -> bytes:
    _name, xml = facturx.get_xml_from_pdf(pdf_bytes, check_xsd=False)
    if not xml:
        raise NoEmbeddedXML("PDF has no embedded invoice XML")
    return xml


def parse_cii(xml: bytes) -> Invoice:
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    root = etree.fromstring(xml, parser)

    doc = _first(root, "ExchangedDocument", "HeaderExchangedDocument")
    seller = _first(root, "//SellerTradeParty")
    buyer = _first(root, "//BuyerTradeParty")
    settlement = _first(
        root,
        "//ApplicableHeaderTradeSettlement",
        "//ApplicableSupplyChainTradeSettlement",
    )
    totals = _first(
        settlement,
        "SpecifiedTradeSettlementHeaderMonetarySummation",
        "SpecifiedTradeSettlementMonetarySummation",
    )
    currency = _text(settlement, "InvoiceCurrencyCode")

    vat_id = None
    if seller is not None:
        for reg in seller.xpath(_xp("SpecifiedTaxRegistration/ID")):
            if reg.get("schemeID") == "VA" and reg.text:
                vat_id = reg.text.strip()
                break

    # BT-110 is the VAT total in invoice currency; BT-111 may repeat it in accounting currency.
    vat_total = None
    if totals is not None:
        candidates = totals.xpath(_xp("TaxTotalAmount"))
        chosen = next(
            (c for c in candidates if c.get("currencyID") in (None, currency)), None
        )
        if chosen is None and candidates:
            chosen = candidates[0]
        vat_total = _dec(_text(chosen))

    iban = _text(
        settlement,
        "SpecifiedTradeSettlementPaymentMeans/PayeePartyCreditorFinancialAccount/IBANID",
    )

    lines = []
    for item in root.xpath(_xp("//IncludedSupplyChainTradeLineItem")):
        line = LineItem(
            name=_text(item, "SpecifiedTradeProduct/Name"),
            quantity=_dec(_text(item, "//BilledQuantity")),
            unit_code=(
                _first(item, "//BilledQuantity").get("unitCode")
                if _first(item, "//BilledQuantity") is not None
                else None
            ),
            net_unit_price=_dec(
                _text(item, "//NetPriceProductTradePrice/ChargeAmount")
            ),
            net_amount=_dec(_text(item, "//LineTotalAmount")),
            vat_rate=_dec(
                _text(
                    item,
                    "//ApplicableTradeTax/RateApplicablePercent",
                    "//ApplicableTradeTax/ApplicablePercent",
                )
            ),
        )
        # ZUGFeRD 1.0 allows pure text lines (a note, no product or amount): not an invoice line.
        if line.model_dump(exclude_none=True):
            lines.append(line)

    return Invoice(
        invoice_number=_text(doc, "ID"),
        issue_date=_date(doc, "IssueDateTime/DateTimeString"),
        type_code=_text(doc, "TypeCode"),
        currency=currency,
        due_date=_date(
            settlement, "SpecifiedTradePaymentTerms/DueDateDateTime/DateTimeString"
        ),
        seller_name=_text(seller, "Name"),
        seller_vat_id=vat_id,
        buyer_name=_text(buyer, "Name"),
        iban=iban.replace(" ", "").upper() if iban else None,
        net_total=_dec(_text(totals, "TaxBasisTotalAmount")),
        vat_total=vat_total,
        gross_total=_dec(_text(totals, "GrandTotalAmount")),
        amount_due=_dec(_text(totals, "DuePayableAmount")),
        lines=lines,
    )


def gold_from_pdf(pdf_bytes: bytes) -> Invoice:
    return parse_cii(extract_xml(pdf_bytes))
