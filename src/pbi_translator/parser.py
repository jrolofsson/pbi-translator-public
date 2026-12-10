"""Strict indentation-aware parser for the supported translatable TMDL subset.

@decision DEC-PR-005
@title Stable identities retain table and hierarchy ancestry
@status accepted
@rationale Hierarchy levels and duplicate detection require more than a string parent.

@decision DEC-STRICT-001
@title Explicit bindings never disappear silently
@status accepted
@rationale Reject unsupported directives and unattached markers with source locations.

@decision DEC-DESC-001
@title Distinct description marker with an explicit or attached caption key
@status accepted
@rationale bind_description keeps description binding separate from literal caption keys.
"""
from __future__ import annotations

import re
from pathlib import Path

from .limits import Limits
from .models import Diagnostic, ModelInventory, TranslatableObject
from .safe_io import FileSizeLimitError, read_bytes_no_follow
from .tmdl import decode_name, decode_value

_OBJECTS = {"model", "table", "column", "measure", "hierarchy", "level"}
_DECL = re.compile(r"^(\w+)\s+('(?:[^']|'')*'|[^\s=]+)(?:\s.*)?$")
_PROP = re.compile(r"^(caption|description|displayFolder)\s*:\s*(.*)$", re.I)
_BIND = re.compile(
    r"^\{\{\s*bind\s*:\s*(?:(caption|displayFolder)\s*:)?"
    r"\s*([A-Za-z0-9][A-Za-z0-9_.-]*)\s*\}\}$",
    re.I,
)
_DESCRIPTION_BIND = re.compile(
    r"^\{\{\s*bind_description\s*:\s*([A-Za-z0-9][A-Za-z0-9_.-]*)\s*\}\}$",
    re.I,
)
_DISPLAY_FOLDER_BIND = re.compile(
    r"^\{\{\s*bind_display_folder\s*:\s*([A-Za-z0-9][A-Za-z0-9_.-]*)\s*\}\}$",
    re.I,
)
_SHORT_DESCRIPTION_BIND = re.compile(r"^\{\{\s*bind_description\s*\}\}$", re.I)
_BIND_INTENT = re.compile(r"\{\{\s*bind", re.I)
_BIND_PROPERTIES = {
    "caption": "caption",
    "displayfolder": "displayFolder",
}


class TmdlInputError(ValueError):
    pass


def _indent(line: str, source: str, line_number: int) -> int:
    prefix = line[: len(line) - len(line.lstrip())]
    if " " in prefix and "\t" in prefix:
        raise TmdlInputError(f"{source}:{line_number}: Mixed tabs and spaces in indentation.")
    return len(prefix.expandtabs(4))


def _comment_indent(line: str) -> int | None:
    prefix = line[: len(line) - len(line.lstrip())]
    if " " in prefix and "\t" in prefix:
        return None
    return len(prefix.expandtabs(4))


def _parse_bind_marker(text: str) -> tuple[str, str] | None:
    """Resolve explicit keyed markers without interpreting caption keys as properties."""
    folder = _DISPLAY_FOLDER_BIND.fullmatch(text.strip())
    if folder is not None:
        return "displayFolder", folder.group(1).strip()
    description = _DESCRIPTION_BIND.fullmatch(text.strip())
    if description is not None:
        return "description", description.group(1).strip()
    marker = _BIND.fullmatch(text.strip())
    if marker is None:
        return None
    property_name = marker.group(1) or "caption"
    return _BIND_PROPERTIES[property_name.casefold()], marker.group(2).strip()


def parse_text(text: str, source: str = "<memory>") -> list[TranslatableObject]:
    stack: list[tuple[int, TranslatableObject]] = []
    completed: list[TranslatableObject] = []
    pending_bindings: dict[str, str] = {}
    pending_description = False
    pending_binding_indent: int | None = None
    pending_line = 0

    def reject_pending() -> None:
        """Report any directive that cannot attach to the next declaration."""
        if pending_bindings or pending_description:
            raise TmdlInputError(
                f"{source}:{pending_line}: binding must immediately precede an object "
                "at the same indentation."
            )

    for line_number, raw_line in enumerate(text.splitlines(), 1):
        stripped = raw_line.strip()
        if not stripped:
            reject_pending()
            pending_bindings.clear()
            pending_description = False
            pending_binding_indent = None
            continue
        if stripped.startswith("///"):
            level = _comment_indent(raw_line)
            binding = _parse_bind_marker(stripped[3:])
            short_description = _SHORT_DESCRIPTION_BIND.fullmatch(stripped[3:].strip())
            if binding is None and short_description is None:
                if _BIND_INTENT.search(stripped):
                    raise TmdlInputError(f"{source}:{line_number}: invalid binding marker.")
                reject_pending()
                pending_bindings.clear()
                pending_description = False
                pending_binding_indent = None
                continue
            level = _indent(raw_line, source, line_number)
            if (
                pending_binding_indent is not None
                and level is not None
                and pending_binding_indent != level
            ):
                reject_pending()
                pending_bindings.clear()
                pending_description = False
            if not pending_line or not (pending_bindings or pending_description):
                pending_line = line_number
            if binding is not None:
                previous = pending_bindings.get(binding[0])
                if previous is not None and previous != binding[1]:
                    raise TmdlInputError(f"{source}:{line_number}: conflicting binding markers.")
                pending_bindings[binding[0]] = binding[1]
            else:
                pending_description = True
            pending_binding_indent = level
            continue
        if stripped.startswith("//"):
            if _BIND_INTENT.search(stripped):
                raise TmdlInputError(f"{source}:{line_number}: binding requires a /// comment.")
            reject_pending()
            pending_bindings.clear()
            pending_description = False
            pending_binding_indent = None
            continue
        prop = _PROP.fullmatch(stripped)
        keyword = stripped.split(None, 1)[0].lower() if stripped.split() else ""
        if prop or keyword in _OBJECTS:
            level = _indent(raw_line, source, line_number)
            while stack and stack[-1][0] >= level:
                completed.append(stack.pop()[1])

        if prop:
            reject_pending()
            pending_bindings.clear()
            pending_description = False
            pending_binding_indent = None
            if not stack:
                raise TmdlInputError(f"{source}:{line_number}: property outside an object.")
            value_raw = prop.group(2)
            value = decode_value(value_raw)
            obj = stack[-1][1]
            binding = _parse_bind_marker(value)
            if binding is not None:
                previous = obj.translation_bindings.get(binding[0])
                if previous is not None and previous != binding[1]:
                    raise TmdlInputError(f"{source}:{line_number}: conflicting binding markers.")
                obj.translation_bindings[binding[0]] = binding[1]
                continue
            if _SHORT_DESCRIPTION_BIND.fullmatch(value):
                caption_key = obj.translation_bindings.get("caption")
                if caption_key is None:
                    raise TmdlInputError(
                        f"{source}:{line_number}: short description binding "
                        "requires a caption binding."
                    )
                if caption_key is not None:
                    obj.translation_bindings.setdefault("description", caption_key)
                continue
            if _BIND_INTENT.search(value):
                raise TmdlInputError(f"{source}:{line_number}: invalid binding marker.")
            name = prop.group(1).lower()
            if name == "caption":
                obj.source_caption = value
            elif name == "description":
                obj.source_description = value
            else:
                obj.source_display_folder = value
            continue

        if keyword in _OBJECTS:
            if pending_binding_indent is not None and pending_binding_indent != level:
                reject_pending()
            if _BIND_INTENT.search(stripped):
                raise TmdlInputError(f"{source}:{line_number}: misplaced binding marker.")
            declaration = _DECL.fullmatch(stripped)
            if not declaration:
                raise TmdlInputError(f"{source}:{line_number}: malformed {keyword} declaration.")
            raw_name = declaration.group(2)
            if raw_name.startswith("'") and not raw_name.endswith("'"):
                raise TmdlInputError(f"{source}:{line_number}: unterminated quoted object name.")
            name = decode_name(raw_name)
            table_name = None
            hierarchy_name = None
            if keyword in {"column", "measure", "hierarchy", "level"}:
                table = next((item for _, item in reversed(stack) if item.kind == "table"), None)
                if table is None:
                    raise TmdlInputError(
                        f"{source}:{line_number}: {keyword} must be nested beneath a table."
                    )
                table_name = table.name
            if keyword == "level":
                hierarchy = next(
                    (item for _, item in reversed(stack) if item.kind == "hierarchy"), None
                )
                if hierarchy is None:
                    raise TmdlInputError(
                        f"{source}:{line_number}: level must be nested beneath a hierarchy."
                    )
                hierarchy_name = hierarchy.name
            obj = TranslatableObject(
                kind=keyword,
                name=name,
                parent=hierarchy_name if keyword == "level" else table_name,
                table_name=table_name,
                hierarchy_name=hierarchy_name,
                source_file=source,
                source_line=line_number,
            )
            if pending_binding_indent is not None and pending_binding_indent != level:
                reject_pending()
            if pending_description and "caption" not in pending_bindings:
                raise TmdlInputError(
                    f"{source}:{pending_line}: short description binding "
                    "requires a caption binding."
                )
            if pending_binding_indent is None or pending_binding_indent == level:
                obj.translation_bindings.update(pending_bindings)
                if pending_description and "caption" in pending_bindings:
                    obj.translation_bindings.setdefault("description", pending_bindings["caption"])
            pending_bindings.clear()
            pending_description = False
            pending_binding_indent = None
            stack.append((level, obj))
            continue
        reject_pending()
        if _BIND_INTENT.search(stripped):
            raise TmdlInputError(f"{source}:{line_number}: misplaced binding marker.")
        level = _comment_indent(raw_line)
        if level is not None:
            while stack and stack[-1][0] >= level:
                completed.append(stack.pop()[1])
        pending_bindings.clear()
        pending_description = False
        pending_binding_indent = None
        # Unsupported TMDL is intentionally ignored; malformed supported syntax is not.
    reject_pending()
    while stack:
        completed.append(stack.pop()[1])
    return completed


def _read_tmdl_file(
    path: Path, limits: Limits, remaining_total: int
) -> tuple[list[TranslatableObject], int]:
    """Parse one file and report the raw byte count for aggregate accounting."""
    try:
        data = read_bytes_no_follow(
            path, max_bytes=min(limits.max_tmdl_file_bytes, remaining_total)
        )
    except FileSizeLimitError as exc:
        if remaining_total < limits.max_tmdl_file_bytes:
            raise ValueError(
                f"Aggregate TMDL input exceeds {limits.max_tmdl_total_bytes} bytes."
            ) from exc
        raise ValueError(f"TMDL file exceeds {limits.max_tmdl_file_bytes} bytes: {path}") from exc
    try:
        return parse_text(data.decode("utf-8"), str(path)), len(data)
    except UnicodeDecodeError as exc:
        raise UnicodeDecodeError(
            exc.encoding,
            exc.object,
            exc.start,
            exc.end,
            f"{exc.reason}; source={path}",
        ) from exc


def parse_file(path: Path) -> list[TranslatableObject]:
    """Parse a single TMDL file under the default input limits."""
    limits = Limits()
    objects, _ = _read_tmdl_file(path, limits, limits.max_tmdl_total_bytes)
    return objects


def build_inventory(files: list[Path], limits: Limits | None = None) -> ModelInventory:
    """Parse model objects without exceeding the aggregate TMDL byte budget."""
    limits = limits or Limits()
    limits.validate()
    remaining = limits.max_tmdl_total_bytes
    inv = ModelInventory()
    seen: dict[tuple[str, ...], TranslatableObject] = {}
    for path in files:
        objects, consumed = _read_tmdl_file(path, limits, remaining)
        remaining -= consumed
        for obj in objects:
            previous = seen.get(obj.identity)
            if previous:
                inv.diagnostics.append(Diagnostic(
                    code="TMDL_DUPLICATE_OBJECT",
                    severity="error",
                    source=obj.source_file,
                    line=obj.source_line,
                    object_path=obj.path,
                    message=(
                        f"Duplicate {obj.kind} {obj.path!r}; first declared at "
                        f"{previous.source_file}:{previous.source_line}."
                    ),
                ))
                continue
            seen[obj.identity] = obj
            if obj.kind == "model":
                inv.model_obj = obj
            else:
                collection = "hierarchies" if obj.kind == "hierarchy" else obj.kind + "s"
                getattr(inv, collection).append(obj)
    if inv.diagnostics:
        raise TmdlInputError("\n".join(item.format() for item in inv.diagnostics))
    return inv
