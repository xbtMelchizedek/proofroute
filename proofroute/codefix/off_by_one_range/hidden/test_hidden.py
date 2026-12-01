from mathx import sum_to

def test_zero_and_negative():
    assert sum_to(0) == 0
    assert sum_to(-4) == 0

def test_large():
    assert sum_to(100) == 5050
