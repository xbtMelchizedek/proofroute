from seqs import chunks

def test_even_split():
    assert chunks([1, 2, 3, 4], 2) == [[1, 2], [3, 4]]

def test_tail():
    assert chunks([1, 2, 3, 4, 5], 2) == [[1, 2], [3, 4], [5]]
