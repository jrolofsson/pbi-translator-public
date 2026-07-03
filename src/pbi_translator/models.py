"""Core immutable-ish data contracts for parsing, translation, and generation.

@decision DEC-PR-001
@title Separate inventory, diagnostics, rendering, validation, and commit
@status accepted
@rationale These contracts keep all potentially failing analysis ahead of filesystem mutation.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional


@dataclass(frozen=True)
class Diagnostic:
    code: str
    severity: str
    message: str
    source: Optional[str] = None
    line: Optional[int] = None
    object_path: Optional[str] = None

    def format(self) -> str:
        location = self.source or ""
        if self.line is not None:
            location += f":{self.line}"
        prefix = f"{location}: " if location else ""
        return f"{self.severity}: {self.code}: {prefix}{self.message}"


@dataclass
class TranslatableObject:
    """One supported TMDL object and its stable ancestry."""

    kind: str
    name: str
    parent: Optional[str] = None
    table_name: Optional[str] = None
    hierarchy_name: Optional[str] = None
    source_caption: Optional[str] = None
    source_description: Optional[str] = None
    source_display_folder: Optional[str] = None
    translation_bindings: dict[str, str] = field(default_factory=dict)
    source_file: Optional[str] = None
    source_line: Optional[int] = None

    @property
    def identity(self) -> tuple[str, ...]:
        if self.kind == "model":
            return ("model", self.name)
        if self.kind == "table":
            return ("table", self.name)
        if self.kind == "level":
            return ("level", self.table_name or "", self.hierarchy_name or "", self.name)
        return (self.kind, self.table_name or self.parent or "", self.name)

    @property
    def path(self) -> str:
        if self.kind == "level":
            return f"{self.table_name}/{self.hierarchy_name}/{self.name}"
        if self.kind in {"column", "measure", "hierarchy"}:
            return f"{self.table_name or self.parent}/{self.name}"
        return self.name


@dataclass
class ModelInventory:
    model_obj: Optional[TranslatableObject] = None
    tables: list[TranslatableObject] = field(default_factory=list)
    columns: list[TranslatableObject] = field(default_factory=list)
    measures: list[TranslatableObject] = field(default_factory=list)
    hierarchies: list[TranslatableObject] = field(default_factory=list)
    levels: list[TranslatableObject] = field(default_factory=list)
    diagnostics: list[Diagnostic] = field(default_factory=list)

    def all_objects(self) -> list[TranslatableObject]:
        values: list[TranslatableObject] = []
        if self.model_obj:
            values.append(self.model_obj)
        for collection in (
            self.tables, self.columns, self.measures, self.hierarchies, self.levels
        ):
            values.extend(collection)
        return values

    def children_of(self, table_name: str) -> list[TranslatableObject]:
        result: list[TranslatableObject] = []
        for values in (self.columns, self.measures, self.hierarchies):
            result.extend(
                item
                for item in values
                if item.table_name == table_name or item.parent == table_name
            )
        return result

    def levels_of(self, table_name: str, hierarchy_name: str) -> list[TranslatableObject]:
        return [
            item for item in self.levels
            if item.table_name == table_name and item.hierarchy_name == hierarchy_name
        ]


@dataclass
class TranslatedProperties:
    caption: Optional[str] = None
    description: Optional[str] = None
    display_folder: Optional[str] = None
    sources: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class DictionaryMetadata:
    source: str
    row: int
    domain: Optional[str] = None
    owner: Optional[str] = None
    description: Optional[str] = None
    is_master_data: Optional[bool] = None


@dataclass
class Coverage:
    culture: str
    counts: dict[str, int] = field(default_factory=dict)
    by_kind_property: dict[str, dict[str, int]] = field(default_factory=dict)
    metadata: list[dict[str, Any]] = field(default_factory=list)

    def add(self, kind: str, prop: str, classification: str) -> None:
        self.counts[classification] = self.counts.get(classification, 0) + 1
        key = f"{kind}.{prop}"
        row = self.by_kind_property.setdefault(key, {})
        row[classification] = row.get(classification, 0) + 1

    @property
    def translated(self) -> int:
        return self.counts.get("external", 0) + self.counts.get("built_in", 0)

    @property
    def total(self) -> int:
        # Supplemental merge/conflict counters describe provenance, not additional
        # source properties, and therefore must not change policy denominators.
        excluded = {"preserved_existing", "conflicting"}
        return sum(value for key, value in self.counts.items() if key not in excluded)

    @property
    def percent(self) -> float:
        return 100.0 if self.total == 0 else self.translated * 100.0 / self.total


@dataclass
class PlannedFile:
    culture: Optional[str]
    destination: Path
    content: str
    action: str
    diff: str
    artifact_type: str = "culture"
    expected_digest: Optional[str] = None


@dataclass
class GenerationPlan:
    files: list[PlannedFile]
    coverage: dict[str, Coverage]
    diagnostics: list[Diagnostic] = field(default_factory=list)
