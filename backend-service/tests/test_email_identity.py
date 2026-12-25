import pytest

from app.core.email_identity import canonical_email


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("A.B+x@Gmail.com", "ab@gmail.com"),
        ("ab@googlemail.com", "ab@gmail.com"),
        ("a.b+tag@example.org", "a.b@example.org"),
        ("  Someone@Example.ORG ", "someone@example.org"),
        ("+only@example.org", "+only@example.org"),
        ("+Tag@GoogleMail.com", "+tag@googlemail.com"),
        ("...+x@gmail.com", "...+x@gmail.com"),
        ("not-an-email", "not-an-email"),
    ],
)
def test_canonical_email(raw: str, expected: str) -> None:
    assert canonical_email(raw) == expected


def test_gmail_variants_are_one_inbox() -> None:
    assert canonical_email("a.b+x@gmail.com") == canonical_email("ab@googlemail.com")


def test_dots_matter_outside_gmail() -> None:
    assert canonical_email("a.b@example.org") != canonical_email("ab@example.org")


def test_an_empty_inbox_name_never_matches_another_address() -> None:
    assert canonical_email("+a@gmail.com") != canonical_email("+b@gmail.com")
    assert canonical_email("+a@gmail.com") != canonical_email("a@gmail.com")
