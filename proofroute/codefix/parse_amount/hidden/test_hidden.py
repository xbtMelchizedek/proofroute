import pytest
from money import parse_amount

def test_one_decimal():
    assert parse_amount("1.5") == 150

def test_rejects():
    for bad in ["", "-1", "1.234", "abc", "1.2.3"]:
        with pytest.raises(ValueError):
            parse_amount(bad)
