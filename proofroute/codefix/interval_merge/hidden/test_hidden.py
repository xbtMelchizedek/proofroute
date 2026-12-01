from iv import merge

def test_unsorted_touching_nested():
    assert merge([[8, 10], [1, 3], [3, 4]]) == [[1, 4], [8, 10]]
    assert merge([[1, 10], [2, 3]]) == [[1, 10]]
    assert merge([]) == []
