from datetime import date
from decimal import Decimal

from invoice_agent_de.gold import parse_cii

CII = b"""<?xml version="1.0" encoding="UTF-8"?>
<rsm:CrossIndustryInvoice
  xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
  xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100"
  xmlns:udt="urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100">
  <rsm:ExchangedDocument>
    <ram:ID>RE-2026-4711</ram:ID>
    <ram:TypeCode>380</ram:TypeCode>
    <ram:IssueDateTime><udt:DateTimeString format="102">20261203</udt:DateTimeString></ram:IssueDateTime>
  </rsm:ExchangedDocument>
  <rsm:SupplyChainTradeTransaction>
    <ram:IncludedSupplyChainTradeLineItem>
      <ram:SpecifiedTradeProduct><ram:Name>Toner HP 305A</ram:Name></ram:SpecifiedTradeProduct>
      <ram:SpecifiedLineTradeAgreement>
        <ram:NetPriceProductTradePrice><ram:ChargeAmount>62.50</ram:ChargeAmount></ram:NetPriceProductTradePrice>
      </ram:SpecifiedLineTradeAgreement>
      <ram:SpecifiedLineTradeDelivery><ram:BilledQuantity unitCode="H87">4</ram:BilledQuantity></ram:SpecifiedLineTradeDelivery>
      <ram:SpecifiedLineTradeSettlement>
        <ram:ApplicableTradeTax><ram:RateApplicablePercent>19</ram:RateApplicablePercent></ram:ApplicableTradeTax>
        <ram:SpecifiedTradeSettlementLineMonetarySummation><ram:LineTotalAmount>250.00</ram:LineTotalAmount></ram:SpecifiedTradeSettlementLineMonetarySummation>
      </ram:SpecifiedLineTradeSettlement>
    </ram:IncludedSupplyChainTradeLineItem>
    <ram:ApplicableHeaderTradeAgreement>
      <ram:SellerTradeParty>
        <ram:Name>Mueller Buerobedarf GmbH</ram:Name>
        <ram:SpecifiedTaxRegistration><ram:ID schemeID="FC">201/113/40209</ram:ID></ram:SpecifiedTaxRegistration>
        <ram:SpecifiedTaxRegistration><ram:ID schemeID="VA">DE123456789</ram:ID></ram:SpecifiedTaxRegistration>
      </ram:SellerTradeParty>
      <ram:BuyerTradeParty><ram:Name>Beispiel AG</ram:Name></ram:BuyerTradeParty>
    </ram:ApplicableHeaderTradeAgreement>
    <ram:ApplicableHeaderTradeSettlement>
      <ram:InvoiceCurrencyCode>EUR</ram:InvoiceCurrencyCode>
      <ram:SpecifiedTradeSettlementPaymentMeans>
        <ram:PayeePartyCreditorFinancialAccount><ram:IBANID>DE89 3704 0044 0532 0130 00</ram:IBANID></ram:PayeePartyCreditorFinancialAccount>
      </ram:SpecifiedTradeSettlementPaymentMeans>
      <ram:SpecifiedTradePaymentTerms>
        <ram:DueDateDateTime><udt:DateTimeString format="102">20261217</udt:DateTimeString></ram:DueDateDateTime>
      </ram:SpecifiedTradePaymentTerms>
      <ram:SpecifiedTradeSettlementHeaderMonetarySummation>
        <ram:TaxBasisTotalAmount>250.00</ram:TaxBasisTotalAmount>
        <ram:TaxTotalAmount currencyID="USD">55.00</ram:TaxTotalAmount>
        <ram:TaxTotalAmount currencyID="EUR">47.50</ram:TaxTotalAmount>
        <ram:GrandTotalAmount>297.50</ram:GrandTotalAmount>
        <ram:DuePayableAmount>297.50</ram:DuePayableAmount>
      </ram:SpecifiedTradeSettlementHeaderMonetarySummation>
    </ram:ApplicableHeaderTradeSettlement>
  </rsm:SupplyChainTradeTransaction>
</rsm:CrossIndustryInvoice>
"""


def test_header_fields():
    inv = parse_cii(CII)
    assert inv.invoice_number == "RE-2026-4711"
    assert inv.issue_date == date(2026, 12, 3)
    assert inv.due_date == date(2026, 12, 17)
    assert inv.type_code == "380"
    assert inv.currency == "EUR"
    assert inv.seller_name == "Mueller Buerobedarf GmbH"
    assert inv.buyer_name == "Beispiel AG"


def test_vat_id_uses_va_scheme_not_tax_number():
    assert parse_cii(CII).seller_vat_id == "DE123456789"


def test_vat_total_picks_invoice_currency():
    inv = parse_cii(CII)
    assert inv.vat_total == Decimal("47.50")
    assert inv.net_total + inv.vat_total == inv.gross_total


def test_iban_is_normalised():
    assert parse_cii(CII).iban == "DE89370400440532013000"


def test_line_items():
    (line,) = parse_cii(CII).lines
    assert line.name == "Toner HP 305A"
    assert line.quantity == Decimal(4)
    assert line.unit_code == "H87"
    assert line.net_unit_price == Decimal("62.50")
    assert line.net_amount == Decimal("250.00")
    assert line.vat_rate == Decimal(19)


def test_xxe_is_not_resolved():
    evil = b"""<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x SYSTEM "file:///c:/windows/win.ini">]>
<rsm:CrossIndustryInvoice xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
 xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100">
<rsm:ExchangedDocument><ram:ID>&x;</ram:ID></rsm:ExchangedDocument></rsm:CrossIndustryInvoice>"""
    assert "fonts" not in (parse_cii(evil).invoice_number or "")


def test_page_label_replaces_only_the_known_invoice():
    from decimal import Decimal

    from invoice_agent_de.gold import use_page_label
    from invoice_agent_de.schema import Invoice, LineItem

    def inv(number):
        return Invoice(
            invoice_number=number,
            gross_total=Decimal("571.04"),
            lines=[LineItem(name=n) for n in "abc"],
        )

    known, other = inv("RE-20150613/503"), inv("RE-1")
    assert use_page_label(known) and not use_page_label(other)
    assert known.gross_total == Decimal("406.82")
    assert known.net_total + known.vat_total == known.gross_total
    assert known.lines[1].net_amount == Decimal("158.00")
    assert other == inv("RE-1")
    dated = inv("RE-20151008/504")
    assert use_page_label(dated) and str(dated.issue_date) == "2015-10-08"


def test_content_key_ignores_spelling():
    from invoice_agent_de.gold import content_key
    from invoice_agent_de.schema import Invoice

    def key(number, gross, seller):
        inv = Invoice(invoice_number=number, gross_total=gross, seller_name=seller)
        return content_key(inv)

    assert key("RE-1", "1.00", "Test Company") == key("re 1", "1.00", "Test company")
    assert key("RE-1", "1.00", "A") != key("RE-1", "-1.00", "A")
