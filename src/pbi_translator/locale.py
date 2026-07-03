"""Small, dependency-free BCP-47-style culture validation and canonicalization."""
from __future__ import annotations

import re

_TAG = re.compile(r"^[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*$")


def canonicalize_culture(value: str) -> str:
    raw = value.strip().replace("_", "-")
    if not _TAG.fullmatch(raw) or any(ch in raw for ch in "/\\."):
        raise ValueError(f"Invalid culture tag {value!r}; use a safe BCP 47 language tag.")
    parts = raw.split("-")
    result = [parts[0].lower()]
    for part in parts[1:]:
        if len(part) == 4 and part.isalpha():
            result.append(part.title())
        elif len(part) == 2 and part.isalpha() or len(part) == 3 and part.isdigit():
            result.append(part.upper())
        else:
            result.append(part.lower())
    return "-".join(result)


def canonicalize_cultures(values: list[str], max_cultures: int) -> list[str]:
    if not values:
        raise ValueError("At least one culture is required.")
    if len(values) > max_cultures:
        raise ValueError(f"Too many cultures: maximum is {max_cultures}.")
    result: list[str] = []
    seen: dict[str, str] = {}
    for value in values:
        culture = canonicalize_culture(value)
        key = culture.lower()
        if key in seen:
            raise ValueError(
                f"Duplicate culture aliases {seen[key]!r} and {value!r} "
                f"canonicalize to {culture!r}."
            )
        seen[key] = value
        result.append(culture)
    return result
