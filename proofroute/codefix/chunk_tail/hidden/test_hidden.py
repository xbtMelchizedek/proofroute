import pytest
from seqs import chunks

def test_bad_n():
    with pytest.raises(ValueError):
        chunks([1], 0)

def test_short():
    assert chunks([1], 3) == [[1]]
    assert chunks([], 3) == []
