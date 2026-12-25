"""Which inbox an address delivers to, for telling one person's accounts apart.

Only for abuse checks (referral farming). Emails are stored and matched at login as typed.
"""

_GMAIL_DOMAINS = {"gmail.com", "googlemail.com"}


def canonical_email(email: str) -> str:
    """Lowercase, drop a `+tag`, and for Gmail drop dots and fold googlemail.com into gmail.com.

    An address with nothing left of its local part is returned lowercased, as typed.
    """
    address = (email or "").strip().lower()
    local, sep, domain = address.rpartition("@")
    if not sep:
        return address
    canonical_local = local.split("+", 1)[0]
    if domain in _GMAIL_DOMAINS:
        canonical_local = canonical_local.replace(".", "")
        domain = "gmail.com"
    if not canonical_local:
        # `+tag@x` has no inbox name left to compare; the address as typed is safer.
        return address
    return f"{canonical_local}@{domain}"
