"""Catch clear provider-domain typos without restricting legitimate mail domains."""


def reject_email_domain_typo(address: str) -> str:
    local, _, domain = address.rpartition("@")
    provider, dot, suffix = domain.lower().rpartition(".")
    if dot and provider in {"gmail", "hotmail", "outlook", "yahoo", "icloud", "live"} and suffix in {"con", "cmo"}:
        raise ValueError(f"Email domain looks misspelled. Did you mean {local}@{provider}.com?")
    return address
