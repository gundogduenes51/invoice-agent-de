"""Field-level comparison of an extracted invoice against the gold label.

Each gold field gets one outcome:
  correct       value matches after normalisation
  wrong         both present, different
  missed        gold present, prediction empty
  hallucinated  gold empty, prediction present
  absent        both empty (not scored)
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from difflib import SequenceMatcher

from .schema import HEADER_FIELDS, Invoice, LineItem

AMOUNT_FIELDS = {"net_total", "vat_total", "gross_total", "amount_due"}
ID_FIELDS = {"invoice_number", "seller_vat_id", "iban"}
NAME_FIELDS = {"seller_name", "buyer_name"}
LINE_FIELDS = (
    "name",
    "quantity",
    "unit_code",
    "net_unit_price",
    "net_amount",
    "vat_rate",
)


def _norm_id(v: str) -> str:
    return re.sub(r"\s+", "", v).upper()


def _norm_name(v: str) -> str:
    v = unicodedata.normalize("NFKC", v).casefold()
    v = re.sub(r"[^\w]+", " ", v)
    return " ".join(v.split())


def _name_match(a: str, b: str) -> bool:
    a, b = _norm_name(a), _norm_name(b)
    return a == b or SequenceMatcher(None, a, b).ratio() >= 0.9


def _num_match(a: Decimal, b: Decimal, tol: Decimal = Decimal("0.005")) -> bool:
    return abs(a - b) <= tol


def _empty(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def compare_value(field_name: str, gold, pred) -> str:
    if _empty(gold) and _empty(pred):
        return "absent"
    if _empty(gold):
        return "hallucinated"
    if _empty(pred):
        return "missed"
    if field_name in AMOUNT_FIELDS or isinstance(gold, Decimal):
        ok = _num_match(Decimal(gold), Decimal(pred))
    elif field_name in ID_FIELDS:
        ok = _norm_id(str(gold)) == _norm_id(str(pred))
    elif field_name in NAME_FIELDS or field_name == "name":
        ok = _name_match(str(gold), str(pred))
    else:
        ok = str(gold).strip().upper() == str(pred).strip().upper()
    return "correct" if ok else "wrong"


def _line_score(g: LineItem, p: LineItem) -> float:
    score = 0.0
    if (
        g.net_amount is not None
        and p.net_amount is not None
        and _num_match(g.net_amount, p.net_amount)
    ):
        score += 1
    if g.name and p.name:
        score += SequenceMatcher(None, _norm_name(g.name), _norm_name(p.name)).ratio()
    # Lines without name or amount (e.g. sub-lines) still match on quantity and price.
    for f in ("quantity", "net_unit_price"):
        a, b = getattr(g, f), getattr(p, f)
        if a is not None and b is not None and _num_match(a, b):
            score += 0.5
    return score


def match_lines(
    gold: list[LineItem], pred: list[LineItem]
) -> list[tuple[LineItem, LineItem | None]]:
    """Greedy one-to-one matching by amount and name similarity (order-independent)."""
    pairs = sorted(
        (
            (_line_score(g, p), gi, pi)
            for gi, g in enumerate(gold)
            for pi, p in enumerate(pred)
        ),
        reverse=True,
    )
    used_g, used_p, matched = set(), set(), {}
    for score, gi, pi in pairs:
        if score < 0.5 or gi in used_g or pi in used_p:
            continue
        used_g.add(gi)
        used_p.add(pi)
        matched[gi] = pred[pi]
    return [(g, matched.get(i)) for i, g in enumerate(gold)]


@dataclass
class DocResult:
    header: dict[str, str]
    lines: dict[str, Counter] = field(default_factory=dict)
    gold_lines: int = 0
    pred_lines: int = 0
    matched_lines: int = 0

    @property
    def header_all_correct(self) -> bool:
        return all(o in ("correct", "absent") for o in self.header.values())


def compare(gold: Invoice, pred: Invoice) -> DocResult:
    header = {
        f: compare_value(f, getattr(gold, f), getattr(pred, f)) for f in HEADER_FIELDS
    }
    res = DocResult(
        header=header, gold_lines=len(gold.lines), pred_lines=len(pred.lines)
    )
    per_field: dict[str, Counter] = defaultdict(Counter)
    for g, p in match_lines(gold.lines, pred.lines):
        if p is None:
            for f in LINE_FIELDS:
                if not _empty(getattr(g, f)):
                    per_field[f]["missed"] += 1
            continue
        res.matched_lines += 1
        for f in LINE_FIELDS:
            per_field[f][compare_value(f, getattr(g, f), getattr(p, f))] += 1
    res.lines = dict(per_field)
    return res


def accuracy(c: Counter) -> float | None:
    scored = c["correct"] + c["wrong"] + c["missed"]
    return c["correct"] / scored if scored else None
