"""The words sent to the AI never tell it to drop a decimal comma (65,44 is 65.44, not 6544)."""
from parsers.llm_parser import _build_prompt


def test_the_prompt_keeps_a_decimal_comma():
    p = _build_prompt('Datum;Betrag;Saldo\n01.12.2026;-65,44;1.234,56')
    assert 'remove commas' not in p
    assert '"65,44" is "65.44"' in p
    assert 'any country' in p
