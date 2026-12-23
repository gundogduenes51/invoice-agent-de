"""Two things invoices to private customers do that business invoices do not.

1. Shops print line prices including VAT. The schema wants net amounts.
2. One PDF can hold several invoices, for example one per ticket.

Both are solved in code: the arithmetic proves the first, the page text shows
the second. No model call is needed.
"""

import re
from decimal import Decimal

from .schema import Invoice, LineItem
from .validate import TOLERANCE, check_totals

CENT = Decimal("0.01")

INVOICE_NUMBER = re.compile(
    r"""
    (?P<label>
        rechnungs-?[ ]?(?:nummer|nr\b\.?)                           # Rechnungsnummer, Rechnungs-Nr.
      | rechnung[ ]*(?:\([0-9]{3}\)[ ]*)?(?:nummer|nr\b\.?|\#)      # Rechnung (380) Nr., Rechnung #
      | invoice[ ]*(?:number|no\b\.?|\#)
    )
    [ ]*[:\#]?[ ]*
    (?P<number>[a-z0-9][a-z0-9/_.-]*[a-z0-9])
    """,
    re.IGNORECASE | re.VERBOSE,
)
# "Gutschrift zu Rechnung Nr. 17" names an older invoice, it is not a second one.
REFERENCE = re.compile(
    r"\b(?:zu|zur|für|ursprüngliche[nr]?|original)[ ]+$", re.IGNORECASE
)


def lines_to_net(inv: Invoice) -> Invoice:
    """Convert line amounts that include VAT to net. Otherwise return inv unchanged.

    Only done when the invoice's own numbers prove it:
    - net_total + vat_total = gross_total, and there is VAT,
    - the line amounts add up to gross_total,
    - after the conversion they add up to net_total (one cent per line for rounding).
    """
    if None in (inv.net_total, inv.vat_total, inv.gross_total) or not inv.lines:
        return inv
    if check_totals(inv) or abs(inv.vat_total) <= TOLERANCE:
        return inv
    if any(i.net_amount is None or i.vat_rate is None for i in inv.lines):
        return inv
    if abs(sum(i.net_amount for i in inv.lines) - inv.gross_total) > TOLERANCE:
        return inv

    lines = [_line_to_net(i) for i in inv.lines]
    net_sum = sum(i.net_amount for i in lines)
    if abs(net_sum - inv.net_total) > CENT * len(lines):
        return inv
    return inv.model_copy(update={"lines": lines})


def _line_to_net(line: LineItem) -> LineItem:
    factor = 1 + line.vat_rate / 100
    net = (line.net_amount / factor).quantize(CENT)
    unit = line.net_unit_price
    # Some shops print the unit price net and only the line total with VAT.
    already_net = (
        unit is not None
        and line.quantity is not None
        and abs(unit * line.quantity - net) <= CENT * max(1, abs(line.quantity))
    )
    if unit is not None and not already_net:
        unit = (unit / factor).quantize(CENT)
    return line.model_copy(update={"net_amount": net, "net_unit_price": unit})


def invoice_numbers(page: str) -> list[str]:
    """The different invoice numbers printed next to a label, in page order."""
    found = []
    for m in INVOICE_NUMBER.finditer(page):
        number = m["number"].upper()
        if not re.search(r"[0-9]", number) or number in found:
            continue
        if REFERENCE.search(page[max(0, m.start() - 25) : m.start()]):
            continue
        found.append(number)
    return found


def check_one_invoice(page: str) -> str | None:
    numbers = invoice_numbers(page)
    if len(numbers) < 2:
        return None
    return (
        f"the PDF contains {len(numbers)} invoice numbers ({', '.join(numbers)}), "
        "but only one invoice was read"
    )
