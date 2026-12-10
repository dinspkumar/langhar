"""Company identity / matching helpers (ported from langhar-old)."""

import re


def normalize_company_name(name: str | None) -> str:
    """Lowercase, collapse whitespace, strip Tally FY/date suffixes."""
    if not name:
        return ""
    s = str(name).strip().lower()
    s = re.sub(
        r"\s*\((?:from\s+)?(?:\d{1,2}-[a-z]{3}-)?\d{4}(?:\s*-\s*\d{2,4})?\)\s*$",
        "",
        s,
        flags=re.IGNORECASE,
    )
    return re.sub(r"\s+", " ", s).strip()


def company_matches(active_company: str | None, target_company: str | None) -> bool:
    if not active_company or not target_company:
        return False
    return normalize_company_name(active_company) == normalize_company_name(target_company)
