from stats import median

def test_does_not_mutate():
    xs = [3, 1, 2]
    median(xs)
    assert xs == [3, 1, 2]

def test_single():
    assert median([7]) == 7
