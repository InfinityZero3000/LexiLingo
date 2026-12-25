"""Which inbox an address delivers to, for telling one person's accounts apart.

Only for abuse checks (referral farming). Emails are stored and matched at login as typed.
"""

_GMAIL_DOMAINS = {"gmail.com", "googlemail.com"}


def canonical_email(email: str) -> str:
    """Lowercase, drop a `+tag`, and for Gmail drop dots and fold googlemail.com into gmail.com."""
    address = (email or "").strip().lower()
    local, sep, domain = address.rpartition("@")
    if not sep:
        return address
    local = local.split("+", 1)[0]
    if domain in _GMAIL_DOMAINS:
        local = local.replace(".", "")
        domain = "gmail.com"
    return f"{local}@{domain}"
