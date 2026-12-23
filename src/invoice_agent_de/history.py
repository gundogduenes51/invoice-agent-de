"""Remember processed invoices to catch duplicates and changed bank accounts.

Everything stays in one local SQLite file. Nothing is deleted or blocked here:
a finding only marks the invoice, the decision belongs to a human.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .schema import Invoice

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "data" / "history.db"

Kind = Literal["duplicate", "review"]


def compare_invoices(new: Invoice, old: Invoice) -> Kind | None:
    """Is `new` the same invoice as `old`? Both are already from the same seller.

    same number, same gross_total               -> "duplicate"
    same number, other gross_total              -> "review"
    other number, same gross_total and same date -> "review"
    everything else                             -> None  (e.g. a monthly rent)

    A missing value (None) is not "the same" as another missing value: without a
    gross_total or an issue_date, the third rule must not apply.

    Use same_number(new, old) for the number. It ignores spaces, dashes and case.
    """
    if same_number(new, old) and new.gross_total == old.gross_total:
        return "duplicate"
    if same_number(new, old):
        return "review"
    if (
        new.gross_total == old.gross_total
        and new.issue_date is not None
        and new.gross_total is not None
        and new.issue_date == old.issue_date
    ):
        return "review"
    return None


def _key(value: str | None) -> str:
    return re.sub(r"[\W_]", "", value or "").lower()


def same_number(a: Invoice, b: Invoice) -> bool:
    """ "RE-100" and "re 100" are the same number; a missing number never matches."""
    return bool(_key(a.invoice_number)) and (
        _key(a.invoice_number) == _key(b.invoice_number)
    )


def iban_is_sellers(inv: Invoice) -> bool:
    """On a credit note (381) the printed IBAN belongs to the customer."""
    return inv.type_code != "381"


def same_seller(a: Invoice, b: Invoice) -> bool:
    """Compare the VAT ID; the name only counts if one of the VAT IDs is missing."""
    if a.seller_vat_id and b.seller_vat_id:
        return _key(a.seller_vat_id) == _key(b.seller_vat_id)
    return bool(_key(a.seller_name)) and _key(a.seller_name) == _key(b.seller_name)


@dataclass
class Finding:
    kind: Kind
    message: str


class History:
    def __init__(self, path: Path | str = DEFAULT_PATH):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS invoices ("
            "id INTEGER PRIMARY KEY, file_hash TEXT, status TEXT, invoice TEXT, "
            "reasons TEXT)"
        )
        columns = [c[1] for c in self.db.execute("PRAGMA table_info(invoices)")]
        if "reasons" not in columns:  # file written by an earlier version
            self.db.execute("ALTER TABLE invoices ADD COLUMN reasons TEXT")

    def close(self) -> None:
        self.db.close()

    def find_file(self, file_hash: str) -> int | None:
        """Id of the same PDF, if it was here before. Needs no extraction."""
        row = self.db.execute(
            "SELECT id FROM invoices WHERE file_hash = ? ORDER BY id", (file_hash,)
        ).fetchone()
        return row[0] if row else None

    def rows(self) -> list[tuple[int, str, Invoice]]:
        rows = self.db.execute("SELECT id, status, invoice FROM invoices ORDER BY id")
        return [(i, s, Invoice.model_validate_json(inv)) for i, s, inv in rows]

    def reasons(self) -> dict[int, list[str]]:
        rows = self.db.execute("SELECT id, reasons FROM invoices")
        return {i: json.loads(r) if r else [] for i, r in rows}

    def check(self, new: Invoice) -> list[Finding]:
        findings = []
        known_ibans = set()
        for old_id, status, old in self.rows():
            if not same_seller(new, old):
                continue
            kind = compare_invoices(new, old)
            if kind:
                findings.append(
                    Finding(
                        kind,
                        f"{new.invoice_number} over {new.gross_total} looks like "
                        f"#{old_id} ({status}): {old.invoice_number} over {old.gross_total}",
                    )
                )
            # Only accepted invoices count. Otherwise the first fake invoice would
            # teach us the wrong IBAN and the second one would pass.
            if status == "ok" and old.iban and iban_is_sellers(old):
                known_ibans.add(_key(old.iban))
        if (
            new.iban
            and iban_is_sellers(new)
            and known_ibans
            and _key(new.iban) not in known_ibans
        ):
            findings.append(
                Finding("review", f"new IBAN {new.iban} for a known seller")
            )
        return findings

    def add(
        self,
        inv: Invoice,
        file_hash: str,
        status: str,
        reasons: list[str] | None = None,
    ) -> int:
        """status: "ok", "review" or "duplicate"."""
        with self.db:
            cur = self.db.execute(
                "INSERT INTO invoices (file_hash, status, invoice, reasons) "
                "VALUES (?, ?, ?, ?)",
                (file_hash, status, inv.model_dump_json(), json.dumps(reasons or [])),
            )
        return cur.lastrowid

    def approve(self, invoice_id: int) -> bool:
        """A human accepted the invoice; from now on its IBAN is known."""
        return self._set_status(invoice_id, "ok")

    def reject(self, invoice_id: int) -> bool:
        """Also takes back an approval: the IBAN is no longer known through it."""
        return self._set_status(invoice_id, "rejected")

    def _set_status(self, invoice_id: int, status: str) -> bool:
        with self.db:
            cur = self.db.execute(
                "UPDATE invoices SET status = ? WHERE id = ?", (status, invoice_id)
            )
        return cur.rowcount == 1
