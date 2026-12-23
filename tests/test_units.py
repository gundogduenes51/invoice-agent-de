import pytest

from invoice_agent_de.units import to_unit_code


@pytest.mark.parametrize(
    ("printed", "code"),
    [
        ("Stk", "H87"),
        ("STK", "H87"),
        ("Stk.", "H87"),
        ("Stück", "H87"),
        ("Std.", "HUR"),
        ("m²", "MTK"),
        ("KWh", "KWH"),
    ],
)
def test_printed_units_become_codes(printed, code):
    assert to_unit_code(printed) == code


@pytest.mark.parametrize("value", [None, "H87", "C62", "HUR", "PCN", "Palette"])
def test_codes_and_unknown_units_stay_unchanged(value):
    assert to_unit_code(value) == value
