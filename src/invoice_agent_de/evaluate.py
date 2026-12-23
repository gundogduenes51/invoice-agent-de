"""Field-level comparison of an extracted invoice against the gold label.

Each gold field gets one outcome:
  correct       value matches after normalisation
  wrong         both present, different
  missed        gold present, prediction empty
  hallucinated  gold empty, prediction present
  absent        both empty (not scored)
  unverifiable  gold name/ID does not appear on the page at all, so the
                sample's XML and its visible page disagree (not scored)
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from difflib import SequenceMatcher

from .schema import HEADER_FIELDS, Invoice, LineItem

AMOUNT_FIELDS = {
    "allowance_total",
    "charge_total",
    "net_total",
    "vat_total",
    "gross_total",
    "amount_due",
}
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


# UN/ECE Rec 20 codes a reader cannot tell apart on the page ("Stk", "Stück").
UNIT_EQUIVALENTS = [{"C62", "H87", "EA", "XPP"}]


def _unit_match(a: str, b: str) -> bool:
    a, b = a.strip().upper(), b.strip().upper()
    return a == b or any(a in s and b in s for s in UNIT_EQUIVALENTS)


# Words that do not identify a party: salutations and legal forms.
_NAME_NOISE = {
    "herr",
    "herrn",
    "frau",
    "firma",
    "fa",
    "gmbh",
    "ag",
    "kg",
    "ohg",
    "ug",
    "e",
    "v",
    "ev",
    "a",
    "g",
    "co",
    "mbh",
    "haftungsbeschränkt",
    "sarl",
    "sas",
    "sa",
    "ltd",
    "limited",
    "inc",
    "llc",
    "bv",
    "srl",
    "spa",
}


def _core_tokens(v: str) -> list[str]:
    return [t for t in _norm_name(v).split() if t not in _NAME_NOISE]


def _name_match_strict(a: str, b: str) -> bool:
    """The day-1 rule only: normalized equality or >= 90% similarity."""
    a, b = _norm_name(a), _norm_name(b)
    return a == b or SequenceMatcher(None, a, b).ratio() >= 0.9


def _name_match(a: str, b: str, prefix_ok: bool = False) -> bool:
    na, nb = _norm_name(a), _norm_name(b)
    if na == nb or SequenceMatcher(None, na, nb).ratio() >= 0.9:
        return True
    ta, tb = _core_tokens(a), _core_tokens(b)
    if ta and tb:
        if ta == tb:
            return True
        # One name contained in the other ("Versicherungsverein Musterstadt" in
        # "MVM Musterhafter Versicherungsverein Musterstadt a.G.").
        short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
        if len(short) >= 2 and set(short) <= set(long_):
            return True
    # Item names: pages often print name and description together ("Luftballon: Bunt, 500ml").
    return (
        prefix_ok and bool(na) and bool(nb) and (na.startswith(nb) or nb.startswith(na))
    )


# UNTDID 1001 codes grouped by what a reader can tell from the page.
_CREDIT = {"381", "261", "262", "296", "308", "396", "420", "458", "532"}
_CORRECTED = {"384", "471", "472", "473"}


def _type_class(code: str) -> str:
    c = code.strip()
    return "credit" if c in _CREDIT else "corrected" if c in _CORRECTED else "invoice"


def _squash(v: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", v)).casefold()


def visible(field_name: str, gold, page: str) -> bool:
    """Is the gold value printed on the page? Only checked for names and identifiers."""
    if page is None or field_name not in ID_FIELDS | NAME_FIELDS:
        return True
    sq = _squash(page)
    if _squash(str(gold)) in sq:
        return True
    if field_name in NAME_FIELDS:
        tokens = _core_tokens(str(gold)) or _norm_name(str(gold)).split()
        return all(t in sq for t in tokens)
    return False


def _num_match(a: Decimal, b: Decimal, tol: Decimal = Decimal("0.005")) -> bool:
    return abs(a - b) <= tol


def _empty(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def compare_value(
    field_name: str, gold, pred, page: str | None = None, strict: bool = False
) -> str:
    """strict=True turns off every rule added after the first model results."""
    if _empty(gold) and _empty(pred):
        return "absent"
    if _empty(gold):
        return "hallucinated"
    if not strict and not visible(field_name, gold, page):
        return "unverifiable"
    if _empty(pred):
        return "missed"
    if field_name in AMOUNT_FIELDS or isinstance(gold, Decimal):
        ok = _num_match(Decimal(gold), Decimal(pred))
    elif field_name in ID_FIELDS:
        ok = _norm_id(str(gold)) == _norm_id(str(pred))
    elif field_name in NAME_FIELDS or field_name == "name":
        ok = (
            _name_match_strict(str(gold), str(pred))
            if strict
            else _name_match(str(gold), str(pred), prefix_ok=field_name == "name")
        )
    elif field_name == "unit_code" and not strict:
        ok = _unit_match(str(gold), str(pred))
    elif field_name == "type_code" and not strict:
        ok = _type_class(str(gold)) == _type_class(str(pred))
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
        return all(
            o in ("correct", "absent", "unverifiable") for o in self.header.values()
        )


def compare(
    gold: Invoice, pred: Invoice, page: str | None = None, strict: bool = False
) -> DocResult:
    header = {
        f: compare_value(f, getattr(gold, f), getattr(pred, f), page, strict)
        for f in HEADER_FIELDS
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
            per_field[f][
                compare_value(f, getattr(g, f), getattr(p, f), None, strict)
            ] += 1
    res.lines = dict(per_field)
    return res


def accuracy(c: Counter) -> float | None:
    scored = c["correct"] + c["wrong"] + c["missed"]
    return c["correct"] / scored if scored else None
