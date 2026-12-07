"""A diagnosis whose "correction" equals the learner's own span is not an error."""
import pytest

from api.services.trace_cag.nodes_v2 import _same_text


@pytest.mark.parametrize("a,b", [
    ("was eaten by me", "was eaten by me"),
    ("Was eaten by me", "was eaten by me."),
    ('"was eaten by me"', "was  eaten by me"),
])
def test_same_text_true(a, b):
    assert _same_text(a, b)


@pytest.mark.parametrize("a,b", [
    ("I has", "I have"),
    ("was eaten by me", "was eaten"),
    ("go", ""),
])
def test_same_text_false(a, b):
    assert not _same_text(a, b)
