"""Repair loop: show failed checks to the model and let it look again.

A passing check does not prove that an answer is right: the model could change
any number until the sum fits. So a new answer is only kept if accept_repair
says so. Otherwise the first answer stays and the invoice goes to a human.
"""

import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from itertools import pairwise

from .consumer import lines_to_net
from .evaluate import AMOUNT_FIELDS, LINE_FIELDS, compare
from .extract import Usage
from .schema import HEADER_FIELDS, Invoice
from .validate import check_iban, check_lines_sum, check_totals, check_vat_id

MAX_ROUNDS = 2

# If one of these becomes None, a check is skipped and its alarm goes silent.
CHECKED_FIELDS = ("net_total", "vat_total", "gross_total", "seller_vat_id", "iban")

REJECTED = (
    "your last correction was rejected: it used an amount that is not printed "
    "in the document, or it removed a value that was there before"
)


def repair_alarms(inv: Invoice, page: str) -> list[str]:
    """Alarms worth a second look by the model.

    A bad IBAN that is printed exactly like that on the page was read
    correctly, so there is nothing to repair.
    """
    alarms = [check_totals(inv), check_lines_sum(inv), check_vat_id(inv)]
    if inv.iban and not iban_on_page(inv.iban, page):
        alarms.append(check_iban(inv))
    return [a for a in alarms if a is not None]


def amount_on_page(amount: Decimal, page: str) -> bool:
    """Is this amount printed on the page? The sign is ignored."""
    return abs(amount) in _page_numbers(page)


def changed_amounts(old: Invoice, new: Invoice) -> list[Decimal]:
    """Every amount in the new answer that was not in the same place before."""
    changed = [
        getattr(new, f)
        for f in HEADER_FIELDS
        if f in AMOUNT_FIELDS
        and getattr(new, f) is not None
        and getattr(new, f) != getattr(old, f)
    ]
    for f in ("net_amount", "net_unit_price"):
        before = Counter(getattr(line, f) for line in old.lines)
        after = Counter(getattr(line, f) for line in new.lines)
        changed += [v for v in (after - before).elements() if v is not None]
    return changed


def removed_values(old: Invoice, new: Invoice) -> list[str]:
    """Names of values the new answer dropped, so that a check may be skipped."""
    removed = [
        f
        for f in CHECKED_FIELDS
        if getattr(old, f) is not None and getattr(new, f) is None
    ]
    if _line_amounts(new) < _line_amounts(old) or (
        old.lines and any(line.net_amount is None for line in new.lines)
    ):
        removed.append("lines")
    return removed


def accept_repair(old: Invoice, new: Invoice, page: str) -> bool:
    """Should the new answer replace the old one?

    True only if all three hold:
    1. The new answer has no alarms left (repair_alarms).
    2. Every changed amount is printed on the page (changed_amounts,
       amount_on_page).
    3. Nothing was removed (removed_values).

    Lines printed with VAT are converted to net, and a converted amount is not
    on the page. So for rule 2 the answer may count as given or as converted.
    """
    net = lines_to_net(new)
    if repair_alarms(net, page):
        return False
    if removed_values(old, new):
        return False
    return any(
        all(amount_on_page(a, page) for a in changed_amounts(old, answer))
        for answer in (new, net)
    )


# ---- The loop ----------------------------------------------------------------


@dataclass
class RepairResult:
    invoice: Invoice
    status: str  # clean | repaired | needs_review
    alarms: list[str] = field(default_factory=list)  # alarms of the first answer
    usages: list[Usage] = field(default_factory=list)  # one per extra model call
    gross_lines: bool = False  # the lines had VAT in them and were converted


def repair(
    extractor, page: str, first: Invoice, max_rounds: int = MAX_ROUNDS
) -> RepairResult:
    as_read, first = first, lines_to_net(first)
    gross_lines = first is not as_read
    alarms = repair_alarms(first, page)
    if not alarms:
        return RepairResult(first, "clean", gross_lines=gross_lines)

    result = RepairResult(first, "needs_review", alarms, gross_lines=gross_lines)
    shown, messages = first, alarms
    for _ in range(max_rounds):
        ex = extractor.repair(page, shown, messages)
        result.usages.append(ex.usage)
        if ex.error:
            break
        # Always compared with the first answer, not with a rejected attempt.
        if accept_repair(first, ex.invoice, page):
            result.invoice, result.status = lines_to_net(ex.invoice), "repaired"
            result.gross_lines = result.invoice is not ex.invoice
            break
        shown = ex.invoice
        messages = repair_alarms(shown, page) or [REJECTED]
    return result


# ---- Measuring ---------------------------------------------------------------


def outcome_changes(
    gold: Invoice, before: Invoice, after: Invoice, page: str
) -> Counter:
    """How many scored values became right (fixed) or stopped being right (broken)."""
    a, b = compare(gold, before, page), compare(gold, after, page)
    good = ("correct", "absent")
    changes: Counter = Counter()
    for f in HEADER_FIELDS:
        was, now = a.header[f] in good, b.header[f] in good
        changes["fixed"] += now and not was
        changes["broken"] += was and not now
    empty: Counter = Counter()
    for f in LINE_FIELDS:
        diff = b.lines.get(f, empty)["correct"] - a.lines.get(f, empty)["correct"]
        changes["fixed"] += max(diff, 0)
        changes["broken"] += max(-diff, 0)
    return changes


# ---- Helpers -----------------------------------------------------------------


def _squash(s: str) -> str:
    return re.sub(r"\s", "", s).upper()


def iban_on_page(iban: str, page: str) -> bool:
    """Printed completely? An IBAN with the last digits cut off does not count."""
    iban = _squash(iban)
    if re.search(re.escape(iban) + r"(?![0-9])", _squash(page)):
        return True
    # A narrow column can wrap the IBAN: the rest stands alone in the next line.
    rows = [[_squash(c) for c in re.split(r" {2,}", r)] for r in page.splitlines()]
    return any(
        cell.endswith(iban[:cut]) and iban[cut:] in below
        for row, below in pairwise(rows)
        for cell in row
        for cut in range(8, len(iban))
    )


def _line_amounts(inv: Invoice) -> int:
    return sum(line.net_amount is not None for line in inv.lines)


def _page_numbers(page: str) -> set[Decimal]:
    """All numbers on the page, German (1.234,50) or English (1,234.50) style."""
    numbers = set()
    for token in re.findall(r"[0-9](?:[0-9.,]*[0-9])?", page):
        cut = max(token.rfind("."), token.rfind(","))
        readings = [re.sub(r"[.,]", "", token)]  # separators are thousands
        if cut >= 0:  # the last separator is the decimal point
            readings.append(re.sub(r"[.,]", "", token[:cut]) + "." + token[cut + 1 :])
        for r in readings:
            try:
                numbers.add(Decimal(r))
            except InvalidOperation:
                continue
    return numbers
