"""Deterministic checks on an extracted invoice: arithmetic and formats, no LLM.

Each check returns None when it passes (or cannot run because a value is
missing) and a short English message when it fails. The repair loop will show
these messages to the model, so a message should name the fields to look at
again and the numbers that disagree.
"""

import re
from decimal import Decimal

from .schema import Invoice

# One cent: printed invoices round every amount to two decimals.
TOLERANCE = Decimal("0.01")


def check_totals(inv: Invoice) -> str | None:
    """EN 16931 rule BR-CO-15: net_total + vat_total = gross_total.

    - If any of the three amounts is None, return None (nothing to check).
    - Compare within TOLERANCE, because of rounding.
    - Credit notes have negative amounts; the rule holds for them too.
    - Example message: "net_total 100.00 + vat_total 19.00 = 119.00, but gross_total is 191.00"
    """

    if inv.net_total is None or inv.vat_total is None or inv.gross_total is None:
        return None
    expected = inv.net_total + inv.vat_total
    diff = abs(expected - inv.gross_total)
    if diff > TOLERANCE:
        return f"net_total {inv.net_total} + vat_total {inv.vat_total} = {expected}, but gross_total is {inv.gross_total}"
    return None


def check_lines_sum(inv: Invoice) -> str | None:
    """EN 16931 rules BR-CO-10 and BR-CO-13:
    sum of the lines' net_amount - allowance_total + charge_total = net_total.

    - If there are no lines, net_total is None, or any line has net_amount None,
      return None.
    - No allowance or charge on the invoice (None) counts as 0.
    - Compare within TOLERANCE.
    """
    if not inv.lines or inv.net_total is None:
        return None
    if any(i.net_amount is None for i in inv.lines):
        return None
    lines_total = sum(i.net_amount for i in inv.lines)
    allowance = inv.allowance_total or Decimal(0)
    charge = inv.charge_total or Decimal(0)
    expected = lines_total - allowance + charge
    diff = abs(expected - inv.net_total)
    if diff > TOLERANCE:
        return (
            f"the lines' net_amount add up to {lines_total}, "
            f"minus allowance_total {allowance} plus charge_total {charge} = {expected}, "
            f"but net_total is {inv.net_total}"
        )
    return None


def iban_valid(iban: str) -> bool:
    """ISO 13616 mod-97 checksum, written by hand (no python-stdnum here).

    1. Remove spaces and make it uppercase.
    2. Move the first 4 characters to the end.
    3. Replace every letter with two digits: A=10, B=11, ..., Z=35.
    4. Read the result as one integer: the IBAN is valid if it mod 97 == 1.

    Also return False for anything that is not 2 letters + 2 digits + 11 to 30
    letters or digits (too short, symbols, ...).
    """
    s = iban.replace(" ", "").upper()
    if not re.fullmatch(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}", s):
        return False
    rearranged = s[4:] + s[:4]
    digits = "".join(str(int(c, 36)) for c in rearranged)
    return int(digits) % 97 == 1


def vat_id_valid(vat_id: str) -> bool:
    """Format check of a VAT identifier (USt-IdNr). No online lookup.

    Remove spaces and make it uppercase, then:
    - DE: "DE" + 9 digits
    - FR: "FR" + 2 letters or digits + 9 digits
    - GB: "GB" + 9 digits
    - any other country: 2 letters + 2 to 12 letters or digits
    Hint: re.fullmatch.
    """
    s = vat_id.replace(" ", "").upper()
    country = s[:2]
    if country == "DE":
        pattern = r"DE[0-9]{9}"
    elif country == "FR":
        pattern = r"FR[A-Z0-9]{2}[0-9]{9}"
    elif country == "GB":
        pattern = r"GB[0-9]{9}"
    else:
        pattern = r"[A-Z]{2}[A-Z0-9]{2,12}"
    return re.fullmatch(pattern, s) is not None


# ---- Wrappers and the entry point ------------------------------------------


def check_iban(inv: Invoice) -> str | None:
    if inv.iban is None or iban_valid(inv.iban):
        return None
    return f"iban {inv.iban} fails the mod-97 checksum"


def check_vat_id(inv: Invoice) -> str | None:
    if inv.seller_vat_id is None or vat_id_valid(inv.seller_vat_id):
        return None
    return f"seller_vat_id {inv.seller_vat_id} is not a valid VAT identifier format"


CHECKS = (check_totals, check_lines_sum, check_iban, check_vat_id)


def validate(inv: Invoice) -> list[str]:
    """Run every check, return the failure messages (empty list = all passed)."""
    return [msg for check in CHECKS if (msg := check(inv)) is not None]
