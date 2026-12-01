from seqs import dedupe

def test_strings_and_empty():
    assert dedupe(["b", "a", "b"]) == ["b", "a"]
    assert dedupe([]) == []
