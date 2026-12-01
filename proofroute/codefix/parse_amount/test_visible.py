from money import parse_amount

def test_basic():
    assert parse_amount("12.34") == 1234
    assert parse_amount("7") == 700

def test_rounding_trap():
    assert parse_amount("0.29") == 29
