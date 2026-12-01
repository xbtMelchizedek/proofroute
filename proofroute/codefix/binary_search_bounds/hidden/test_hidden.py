from search import find

def test_cases():
    xs = [1, 3, 5, 7, 9]
    assert [find(xs, v) for v in xs] == [0, 1, 2, 3, 4]
    assert find(xs, 4) == -1
    assert find([], 1) == -1
    assert find([2], 2) == 0
