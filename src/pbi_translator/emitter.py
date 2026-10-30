"""Culture rendering, coverage collection, and compatibility write wrapper.

@decision DEC-CAPTION-003
@title Match Microsoft culture declaration and translation layout
@status accepted
@rationale Microsoft serialization uses cultureInfo, no interior blank lines, two
terminal newlines, and omits empty translations. Existing accepted headers survive merges.

@decision DEC-CAPTION-001
@title Emit only necessary caption quotes in fresh and merged cultures
@status accepted
@rationale The shared value encoder preserves complex values while simple captions
remain stable after Fabric removes unnecessary quotes during sync.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from .dictionary import GlobalDictionary
from .models import Coverage, ModelInventory, TranslatableObject, TranslatedProperties
from .tmdl import encode_name as _encode_name
from .tmdl import encode_property, validate_generated
from .tmdl import encode_value as _encode_value  # noqa: F401 - compatibility export
from .translator import SUPPORTED_CULTURES, translate_object

_TAB = "\t"


def _props(
    obj: TranslatableObject,
    translated: TranslatedProperties,
    indent: int,
    coverage: Coverage | None,
) -> list[str]:
    lines: list[str] = []
    for attr, tmdl_name in (
        ("caption", "caption"), ("description", "description"),
        ("display_folder", "displayFolder"),
    ):
        value = getattr(translated, attr)
        classification = translated.sources.get(tmdl_name, "missing")
        if coverage and (value is not None or classification == "missing"):
            coverage.add(obj.kind, tmdl_name, classification)
        if value is None or value == "":
            continue
        encoded = encode_property(obj.kind, obj.name, tmdl_name, value)
        lines.append(f"{_TAB * indent}{tmdl_name}: {encoded}")
    return lines


def emit_culture(
    inventory: ModelInventory,
    culture: str,
    dictionary: Optional[GlobalDictionary] = None,
    dictionary_only: bool = False,
    coverage: Coverage | None = None,
    preserve_technical_names: bool = False,
) -> str:
    lines = [f"cultureInfo {culture}", f"{_TAB}translations"]
    model = inventory.model_obj
    if model is None:
        raise ValueError("A model declaration is required.")
    model_props = translate_object(
        model, culture, dictionary, dictionary_only, preserve_technical_names
    )
    lines.append(f"{_TAB * 2}model {_encode_name(model.name)}")
    lines.extend(_props(model, model_props, 3, coverage))
    lines.append("")
    for table in inventory.tables:
        table_props = translate_object(
            table, culture, dictionary, dictionary_only, preserve_technical_names
        )
        child_lines: list[str] = []
        for child in inventory.children_of(table.name):
            child_props = translate_object(
                child, culture, dictionary, dictionary_only, preserve_technical_names
            )
            nested: list[str] = []
            if child.kind == "hierarchy":
                for level in inventory.levels_of(table.name, child.name):
                    level_props = translate_object(
                        level, culture, dictionary, dictionary_only,
                        preserve_technical_names,
                    )
                    level_prop_lines = _props(level, level_props, 6, coverage)
                    if level_prop_lines:
                        nested.extend([
                            f"{_TAB * 5}level {_encode_name(level.name)}",
                            *level_prop_lines, "",
                        ])
            child_prop_lines = _props(child, child_props, 5, coverage)
            if child_prop_lines or nested:
                child_lines.extend([
                    f"{_TAB * 4}{child.kind} {_encode_name(child.name)}",
                    *child_prop_lines, *nested, "",
                ])
        table_prop_lines = _props(table, table_props, 4, coverage)
        if not table_prop_lines and not child_lines:
            continue
        lines.extend([
            f"{_TAB * 3}table {_encode_name(table.name)}",
            *table_prop_lines, "", *child_lines,
        ])
    lines = [line for line in lines if line]
    if len(lines) == 3:  # A model ancestor without any translated properties.
        lines = lines[:1]
    text = "\n".join(lines) + "\n\n"
    validate_generated(text, culture)
    return text


def write_culture_files(
    inventory: ModelInventory,
    output_dir: Path,
    cultures: Optional[list[str]] = None,
    dictionary: Optional[GlobalDictionary] = None,
    dictionary_only: bool = False,
    preserve_technical_names: bool = False,
) -> dict[str, Path]:
    """Backward-compatible wrapper using the hardened generation transaction."""
    from .pipeline import build_generation_plan, commit_generation_plan
    plan = build_generation_plan(
        inventory, output_dir, cultures or list(SUPPORTED_CULTURES),
        dictionary=dictionary, dictionary_only=dictionary_only,
        preserve_technical_names=preserve_technical_names,
        replace_existing=True, force_replace_file=True,
    )
    commit_generation_plan(plan)
    return {
        item.culture: item.destination
        for item in plan.files
        if item.culture is not None
    }
