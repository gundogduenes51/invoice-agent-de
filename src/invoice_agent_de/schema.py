"""Invoice data model.

Field names follow the semantic model of EN 16931 (the European e-invoicing
standard). Each field documents its Business Term (BT) code, so the same model
can be filled from a ZUGFeRD/XRechnung XML file or from an LLM reading a PDF.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field


class LineItem(BaseModel):
    name: str | None = Field(None, description="BT-153 Item name")
    quantity: Decimal | None = Field(None, description="BT-129 Invoiced quantity")
    unit_code: str | None = Field(
        None, description="BT-130 Unit of measure (UN/ECE Rec 20)"
    )
    net_unit_price: Decimal | None = Field(None, description="BT-146 Item net price")
    net_amount: Decimal | None = Field(
        None, description="BT-131 Invoice line net amount"
    )
    vat_rate: Decimal | None = Field(
        None, description="BT-152 Invoiced item VAT rate in percent"
    )


class Invoice(BaseModel):
    invoice_number: str | None = Field(None, description="BT-1 Invoice number")
    issue_date: date | None = Field(None, description="BT-2 Invoice issue date")
    type_code: str | None = Field(
        None, description="BT-3 Invoice type code (380 invoice, 381 credit note)"
    )
    currency: str | None = Field(
        None, description="BT-5 Invoice currency code (ISO 4217)"
    )
    due_date: date | None = Field(None, description="BT-9 Payment due date")

    seller_name: str | None = Field(None, description="BT-27 Seller name")
    seller_vat_id: str | None = Field(
        None, description="BT-31 Seller VAT identifier (USt-IdNr)"
    )
    buyer_name: str | None = Field(None, description="BT-44 Buyer name")

    iban: str | None = Field(
        None, description="BT-84 Payment account identifier (IBAN)"
    )

    # None when there is none (0.00 counts as none). Positive numbers on a normal invoice.
    allowance_total: Decimal | None = Field(
        None, description="BT-107 Sum of document level discounts"
    )
    charge_total: Decimal | None = Field(
        None, description="BT-108 Sum of document level charges"
    )
    net_total: Decimal | None = Field(
        None, description="BT-109 Invoice total amount without VAT"
    )
    vat_total: Decimal | None = Field(
        None, description="BT-110 Invoice total VAT amount"
    )
    gross_total: Decimal | None = Field(
        None, description="BT-112 Invoice total amount with VAT"
    )
    amount_due: Decimal | None = Field(
        None, description="BT-115 Amount due for payment"
    )

    lines: list[LineItem] = Field(
        default_factory=list, description="BG-25 Invoice lines"
    )


# Header fields the eval scores one by one (lines are scored separately).
HEADER_FIELDS: tuple[str, ...] = tuple(f for f in Invoice.model_fields if f != "lines")
