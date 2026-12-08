"""Canonical TMDL encoders and strict local structural validator.

@decision DEC-CAPTION-002
@title Match Microsoft TOM single-line text quoting and decoding
@status accepted
@rationale Official Microsoft.AnalysisServices 19.118.3 roundtrips whitespace and
paired edge quotes with wrappers, but leaves colons and unmatched quotes raw.
Literal line breaks fail official reparse, so reject them before generation writes.

@decision DEC-CAPTION-004
@title Fix upstream ignoring column and table captions that differ only by case
@status accepted
@rationale Append one space and quote case-only column and table captions at serialization,
including preserved merge values, without altering dictionary or translation data.
"""
from __future__ import annotations

import re

_REQUIRES_NAME_QUOTING = re.compile(r"[.=:']|\s")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_DECLARATION = re.compile(r"^(model|table|column|measure|hierarchy|level)\s+(.+)$")
_PROPERTY = re.compile(r"^(caption|description|displayFolder)\s*:\s*(.*)$")
_CASE_ONLY_CAPTION_KINDS = ("column", "table")


def encode_name(name: str) -> str:
    if _CONTROL.search(name) or "\r" in name or "\n" in name or "\t" in name:
        raise ValueError("TMDL object names cannot contain control characters.")
    if name and not _REQUIRES_NAME_QUOTING.search(name):
        return name
    return "'" + name.replace("'", "''") + "'"


def encode_value(value: str, *, always_quote: bool = False) -> str:
    if _CONTROL.search(value) or "\r" in value or "\n" in value:
        raise ValueError("TMDL property values cannot contain control characters or line breaks.")
    quote = (
        always_quote or value != value.strip() or value == ""
        or (value.startswith('"') and value.endswith('"'))
    )
    return '"' + value.replace('"', '""') + '"' if quote else value


def encode_property(kind: str, object_name: str, property_name: str, value: str) -> str:
    """Encode fresh or merged properties with the upstream case-only caption fix."""
    if (
        kind in _CASE_ONLY_CAPTION_KINDS and property_name == "caption"
        and value != object_name and value.casefold() == object_name.casefold()
    ):
        # Fix: upstream ignores captions differing only by letter case.
        # A trailing ASCII space makes the value distinct and forces quoted TMDL.
        return encode_value(value + " ", always_quote=True)
    return encode_value(value)


def _decode_quoted(raw: str, quote: str, label: str) -> str:
    if not raw.startswith(quote):
        raise ValueError(f"{label} does not start with {quote}.")
    result: list[str] = []
    index = 1
    while index < len(raw):
        char = raw[index]
        if char != quote:
            result.append(char)
            index += 1
            continue
        if index + 1 < len(raw) and raw[index + 1] == quote:
            result.append(quote)
            index += 2
            continue
        if index != len(raw) - 1:
            raise ValueError(f"{label} has trailing text after its closing quote.")
        return "".join(result)
    raise ValueError(f"{label} has an unterminated quoted token.")


def decode_name(raw: str) -> str:
    raw = raw.strip()
    if raw.startswith("'"):
        value = _decode_quoted(raw, "'", "TMDL object name")
        if encode_name(value) != raw:
            raise ValueError("TMDL object name is not canonically round-trippable.")
        return value
    if not raw or _CONTROL.search(raw) or _REQUIRES_NAME_QUOTING.search(raw):
        raise ValueError("Invalid unquoted TMDL object name.")
    return raw


def decode_value(raw: str, *, always_quote: bool = False) -> str:
    if "\r" in raw or "\n" in raw or _CONTROL.search(raw):
        raise ValueError("Invalid TMDL property value: control characters or line breaks.")
    raw = raw.strip()
    if len(raw) >= 2 and raw.startswith('"') and raw.endswith('"'):
        value = _decode_quoted(raw, '"', "TMDL property value")
        if encode_value(value, always_quote=True) != raw:
            raise ValueError("TMDL property value is not canonically round-trippable.")
        return value
    if "\r" in raw or "\n" in raw or _CONTROL.search(raw):
        raise ValueError("Invalid unquoted TMDL property value.")
    if encode_value(raw) != raw:
        raise ValueError("TMDL property value requires quoting.")
    return raw


def culture_declaration_keyword(text: str, culture: str) -> str:
    """Validate and return the supported culture declaration keyword."""
    lines = text.splitlines()
    if not lines:
        raise ValueError("Generated TMDL has an unexpected culture declaration.")
    for keyword in ("culture", "cultureInfo"):
        if lines[0] == f"{keyword} {culture}":
            return keyword
    raise ValueError("Generated TMDL has an unexpected culture declaration.")


def validate_generated(text: str, culture: str) -> None:
    if "\x00" in text:
        raise ValueError("Generated TMDL contains NUL.")
    lines = text.splitlines()
    culture_declaration_keyword(text, culture)
    if all(not line.strip() for line in lines[1:]):
        return
    if len(lines) < 2 or lines[1] != "\ttranslations":
        raise ValueError("Generated TMDL is missing the translations block.")
    seen: set[tuple[str, ...]] = set()
    stack: list[tuple[int, str, str]] = []
    for number, line in enumerate(lines[2:], 3):
        if not line.strip():
            continue
        if line.lstrip().startswith("//"):
            raise ValueError(f"Unsupported generated comment at line {number}.")
        prefix = line[: len(line) - len(line.lstrip("\t"))]
        if line[len(prefix):] != line.lstrip():
            raise ValueError(f"Generated indentation must use tabs at line {number}.")
        indent = len(prefix)
        stripped = line.strip()
        prop = _PROPERTY.fullmatch(stripped)
        if prop:
            if not stack:
                raise ValueError(f"Property without object at generated line {number}.")
            decode_value(prop.group(2), always_quote=prop.group(1) == "caption")
            continue
        if any(stripped.startswith(name) for name in ("caption", "description", "displayFolder")):
            raise ValueError(f"Malformed generated property at line {number}.")
        match = _DECLARATION.fullmatch(stripped)
        if not match:
            raise ValueError(f"Unsupported generated syntax at line {number}.")
        while stack and stack[-1][0] >= indent:
            stack.pop()
        kind, raw_name = match.groups()
        name = decode_name(raw_name)
        ancestry = tuple(item[2] for item in stack)
        key = ancestry + (kind, name)
        if key in seen:
            raise ValueError(f"Duplicate generated translation target at line {number}: {name!r}.")
        seen.add(key)
        stack.append((indent, kind, name))
