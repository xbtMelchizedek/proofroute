from text import slugify

def test_edges():
    assert slugify("  Proof of Result!  ") == "proof-of-result"
    assert slugify("x_y.z") == "x-y-z"
    assert slugify("") == ""
