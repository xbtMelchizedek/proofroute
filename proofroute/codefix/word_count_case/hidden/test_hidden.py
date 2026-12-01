from wc import word_counts

def test_whitespace():
    assert word_counts("  a\nb\ta  ") == {"a": 2, "b": 1}
    assert word_counts("") == {}
