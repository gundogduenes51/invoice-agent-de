"""Read the machine-readable XML embedded in a ZUGFeRD / Factur-X PDF.

This is the deterministic path of the pipeline (no LLM): when a valid XML is
present it is the source of truth. In the eval, the same parser produces the
gold labels the LLM output is compared against.

Supports UN/CEFACT CII as used by ZUGFeRD 2.x / Factur-X / XRechnung-CII and
the older ZUGFeRD 1.0 layout. Paths are matched by local element name so both
namespace sets work with one parser.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import facturx
from lxml import etree

from .schema import Invoice, LineItem


class NoEmbeddedXML(Exception):
    pass


# Sample PDFs whose XML shows other dates or amounts than the page. The model only sees
# the page, so these labels were read from the page by hand (corrected score only).
# Found by one rule on all 190 labels: is the date or total printed on the page?
# Key: invoice number and the gross total in the XML. Lines: position -> fields.
PAGE_LABELS: dict[tuple[str, str], dict] = {
    ("RE-20150613/503", "571.04"): {
        "net_total": "358.00",
        "vat_total": "48.82",
        "gross_total": "406.82",
        "amount_due": "406.82",
        "lines": {
            1: {"quantity": "200", "net_amount": "158.00"},
            2: {"quantity": "400", "net_amount": "40.00"},
        },
    },
    # The XML says 2014. Two layouts.
    ("RE-20151008/504", "571.04"): {
        "issue_date": "2015-10-08",
        "due_date": "2015-10-29",
    },
    # The page rounds the VAT of goods and shipping separately: 152.83 + 0.95.
    ("RE1001", "963.11"): {
        "vat_total": "153.78",
        "gross_total": "963.12",
        "amount_due": "963.12",
    },
}


def use_page_label(inv: Invoice) -> bool:
    """Replace the values that differ from the page. Returns True if it did."""
    label = PAGE_LABELS.get((inv.invoice_number or "", str(inv.gross_total)))
    if label is None:
        return False
    for field, value in label.items():
        if field.endswith("_date"):
            setattr(inv, field, date.fromisoformat(value))
        elif field != "lines":
            setattr(inv, field, Decimal(value))
    for position, fields in label.get("lines", {}).items():
        for field, value in fields.items():
            setattr(inv.lines[position], field, Decimal(value))
    return True


def content_key(inv: Invoice) -> str:
    """Same for one invoice in several layouts. Without the seller, because the
    samples spell it differently ("Test Company" / "Test company")."""
    number = re.sub(r"\W", "", (inv.invoice_number or "").lower())
    return f"{number}|{inv.gross_total}"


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


_BIS_DATE = re.compile(
    r"\bbis\s+(?:zum\s+)?(\d{1,2})\.(\d{1,2})\.(\d{4})", re.IGNORECASE
)


def _due_from_terms(settlement: etree._Element | None) -> date | None:
    """Some samples state the due date only in the payment terms text ("netto bis 12.08.2018")."""
    text = _text(settlement, "SpecifiedTradePaymentTerms/Description")
    text = text or ""
    # Prefer the net due date; a bare "bis" next to a cash discount may be the Skonto date.
    netto = re.search(r"netto\s+(?:zahlbar\s+)?bis", text, re.IGNORECASE)
    if netto:
        m = _BIS_DATE.search(text, netto.start())
    elif "skonto" in text.lower():
        return None
    else:
        m = _BIS_DATE.search(text)
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def _fix_gross_line_amount(line: LineItem) -> bool:
    """Old ZUGFeRD 1.0 samples put the VAT-inclusive amount in LineTotalAmount.

    If quantity x net price matches the line amount only after adding VAT, the
    page shows the net amount, so the gold label is corrected to it.
    """
    q, price, amount, rate = (
        line.quantity,
        line.net_unit_price,
        line.net_amount,
        line.vat_rate,
    )
    if None in (q, price, amount, rate) or not rate:
        return False
    net = q * price
    tol = Decimal("0.01")
    if abs(net - amount) <= tol:
        return False
    if abs(net * (1 + rate / 100) - amount) <= tol:
        line.net_amount = net.quantize(Decimal("0.01"))
        return True
    return False


def parse_cii(
    xml: bytes, corrections: list[str] | None = None, fix: bool = True
) -> Invoice:
    """fix=False returns the XML as is, without the two gold corrections (strict eval)."""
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
            if fix and _fix_gross_line_amount(line) and corrections is not None:
                corrections.append("line_amount_gross_to_net")
            lines.append(line)

    due_date = _date(
        settlement, "SpecifiedTradePaymentTerms/DueDateDateTime/DateTimeString"
    )
    if due_date is None and fix:
        due_date = _due_from_terms(settlement)
        if due_date is not None and corrections is not None:
            corrections.append("due_date_from_terms_text")

    return Invoice(
        invoice_number=_text(doc, "ID"),
        issue_date=_date(doc, "IssueDateTime/DateTimeString"),
        type_code=_text(doc, "TypeCode"),
        currency=currency,
        due_date=due_date,
        seller_name=_text(seller, "Name"),
        seller_vat_id=vat_id,
        buyer_name=_text(buyer, "Name"),
        iban=iban.replace(" ", "").upper() if iban else None,
        allowance_total=_dec(_text(totals, "AllowanceTotalAmount")) or None,
        charge_total=_dec(_text(totals, "ChargeTotalAmount")) or None,
        net_total=_dec(_text(totals, "TaxBasisTotalAmount")),
        vat_total=vat_total,
        gross_total=_dec(_text(totals, "GrandTotalAmount")),
        amount_due=_dec(_text(totals, "DuePayableAmount")),
        lines=lines,
    )


def gold_from_pdf(pdf_bytes: bytes) -> Invoice:
    return parse_cii(extract_xml(pdf_bytes))
