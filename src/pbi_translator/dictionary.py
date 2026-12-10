"""Bounded external dictionary with deterministic conflict detection and provenance.

@decision DEC-DESC-002
@title Separate optional description namespace with legacy compatibility
@status accepted
@rationale Dedicated descriptions cannot fall through to captions for missing keys/cultures.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from io import StringIO
from pathlib import Path
from typing import Optional

from .limits import Limits
from .locale import canonicalize_culture
from .models import DictionaryMetadata
from .safe_io import FileSizeLimitError, read_bytes_no_follow, stat_regular_no_follow

_SEPARATORS = re.compile(r"[\s_-]+")
_RESERVED_METADATA = {
    "source", "source_field", "domain", "owner", "description",
    "is_master_data", "is_active",
}
_LEGACY_WIDE = {"sv": "sv-SE", "en": "en-US"}


def normalize_dictionary_key(value: str) -> str:
    return _SEPARATORS.sub("", value.strip().casefold())


@dataclass
class GlobalDictionary:
    entries: dict[str, dict[str, str]] = field(default_factory=dict)
    normalized_entries: dict[str, dict[str, str]] = field(default_factory=dict)
    provenance: dict[tuple[str, str], list[DictionaryMetadata]] = field(default_factory=dict)
    normalize_separators: bool = False
    prefix_replace: bool = False
    warnings: list[str] = field(default_factory=list)
    descriptions: GlobalDictionary | None = field(default=None, repr=False)

    def configure_descriptions(self) -> GlobalDictionary:
        """Enable dedicated descriptions, including when all configured values are empty."""
        if self.descriptions is None:
            self.descriptions = GlobalDictionary(
                normalize_separators=self.normalize_separators,
                prefix_replace=self.prefix_replace,
                warnings=self.warnings,
            )
        return self.descriptions

    def add_description(
        self,
        source: str,
        culture: str,
        translated: str,
        metadata: DictionaryMetadata | None = None,
    ) -> None:
        """Add a description with independent conflict detection and provenance."""
        self.configure_descriptions().add_translation(source, culture, translated, metadata)

    def lookup_description(self, source: Optional[str], culture: str) -> Optional[str]:
        """Use captions only for legacy dictionaries without a description namespace."""
        namespace = self.descriptions if self.descriptions is not None else self
        return namespace.lookup(source, culture)

    def description_metadata_for(
        self,
        source: str,
        culture: str,
    ) -> list[DictionaryMetadata]:
        """Return provenance from the effective description namespace."""
        namespace = self.descriptions if self.descriptions is not None else self
        return namespace.metadata_for(source, culture)

    def _row(self, source: Optional[str]) -> Optional[dict[str, str]]:
        if source is None:
            return None
        key = source.strip().casefold()
        row = self.entries.get(key)
        if row is not None or not self.normalize_separators:
            return row
        return self.normalized_entries.get(normalize_dictionary_key(source))

    def lookup_exact(self, source: Optional[str], culture: str) -> Optional[str]:
        """Resolve a complete key, with configured normalization but no prefix fallback."""
        row = self._row(source)
        return row.get(culture) if row else None

    def lookup(self, source: Optional[str], culture: str) -> Optional[str]:
        row = self._row(source)
        if row and culture in row:
            return row[culture]
        if source is None or not self.prefix_replace:
            return None
        parts = re.split(r"([\s_-]+)", source.strip())
        for end in range(len(parts) - 2, 0, -2):
            prefix, suffix = "".join(parts[:end]), "".join(parts[end:])
            row = self._row(prefix)
            if row and row.get(culture):
                return row[culture] + suffix
        return None

    def has_translation(self, source: Optional[str], culture: str) -> bool:
        return self.lookup(source, culture) is not None

    def add_translation(
        self,
        source: str,
        culture: str,
        translated: str,
        metadata: DictionaryMetadata | None = None,
    ) -> None:
        source_clean, value = source.strip(), translated.strip()
        if not source_clean or not value:
            return
        culture = canonicalize_culture(culture)
        raw_key = source_clean.casefold()
        normalized_key = normalize_dictionary_key(source_clean)
        metadata = metadata or DictionaryMetadata(source="<programmatic>", row=0)
        key = (raw_key, culture)
        previous = self.entries.get(raw_key, {}).get(culture)
        if previous is not None:
            if previous != value:
                first = self.provenance[key][0]
                raise ValueError(
                    f"Conflicting dictionary translation for {source_clean!r}/{culture}: "
                    f"{first.source}:{first.row} has {previous!r}, "
                    f"{metadata.source}:{metadata.row} has {value!r}."
                )
            self.provenance.setdefault(key, []).append(metadata)
            self.warnings.append(
                f"Exact duplicate dictionary entry for {source_clean!r}/{culture} "
                f"at {metadata.source}:{metadata.row}."
            )
            return
        if self.normalize_separators:
            normalized_previous = self.normalized_entries.get(normalized_key, {}).get(culture)
            if normalized_previous is not None and normalized_previous != value:
                raise ValueError(
                    f"Conflicting normalized dictionary translation for "
                    f"{source_clean!r}/{culture}: {normalized_previous!r} versus {value!r} "
                    f"at {metadata.source}:{metadata.row}."
                )
        self.entries.setdefault(raw_key, {})[culture] = value
        self.provenance.setdefault(key, []).append(metadata)
        if self.normalize_separators:
            self.normalized_entries.setdefault(normalized_key, {})[culture] = value

    def metadata_for(self, source: str, culture: str) -> list[DictionaryMetadata]:
        return self.provenance.get((source.strip().casefold(), culture), [])


def _bool(value: str | None) -> Optional[bool]:
    if value is None or not value.strip():
        return None
    return value.strip().lower() in {"1", "true", "yes"}


def load_global_dictionary(
    path: Path,
    *,
    normalize_separators: bool = False,
    prefix_replace: bool = False,
    limits: Limits | None = None,
) -> GlobalDictionary:
    limits = limits or Limits()
    try:
        size = stat_regular_no_follow(path).st_size
    except ValueError as exc:
        raise ValueError(
            f"Symlinked or non-regular dictionary file is not allowed: {path}"
        ) from exc
    if size > limits.max_csv_bytes:
        raise ValueError(f"Dictionary CSV exceeds {limits.max_csv_bytes} bytes.")
    dictionary = GlobalDictionary(
        normalize_separators=normalize_separators, prefix_replace=prefix_replace
    )
    old_limit = csv.field_size_limit()
    csv.field_size_limit(limits.max_csv_field_bytes)
    try:
        content = read_bytes_no_follow(path, max_bytes=limits.max_csv_bytes).decode("utf-8-sig")
        with StringIO(content, newline="") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames:
                raise ValueError("Dictionary CSV must contain headers.")
            if len(reader.fieldnames) > limits.max_csv_columns:
                raise ValueError(f"Dictionary CSV exceeds {limits.max_csv_columns} columns.")
            names = [name.strip() for name in reader.fieldnames if name]
            if "source" in names:
                source_column = "source"
            elif "source_field" in names:
                source_column = "source_field"
            else:
                source_column = None
            if source_column is None:
                raise ValueError("Dictionary CSV requires 'source' or 'source_field'.")
            culture_columns: dict[str, str] = {}
            description_columns: dict[str, str] = {}
            for name in names:
                if name.startswith("description:"):
                    description_columns[name] = canonicalize_culture(name.split(":", 1)[1])
                    dictionary.configure_descriptions()
                    continue
                if name in _RESERVED_METADATA:
                    continue
                try:
                    culture_columns[name] = canonicalize_culture(_LEGACY_WIDE.get(name, name))
                except ValueError:
                    continue
            for row_number, row in enumerate(reader, 2):
                if row_number - 1 > limits.max_csv_rows:
                    raise ValueError(f"Dictionary CSV exceeds {limits.max_csv_rows} data rows.")
                source = (row.get(source_column) or "").strip()
                if not source:
                    continue
                if (row.get("is_active") or "").strip().lower() in {"0", "false", "no"}:
                    continue
                metadata = DictionaryMetadata(
                    source=str(path), row=row_number,
                    domain=(row.get("domain") or "").strip() or None,
                    owner=(row.get("owner") or "").strip() or None,
                    description=(row.get("description") or "").strip() or None,
                    is_master_data=_bool(row.get("is_master_data")),
                )
                for column, culture in culture_columns.items():
                    value = row.get(column)
                    if value and value.strip():
                        dictionary.add_translation(source, culture, value, metadata)
                for column, culture in description_columns.items():
                    value = row.get(column)
                    if value and value.strip():
                        dictionary.add_description(source, culture, value, metadata)
    except FileSizeLimitError as exc:
        raise ValueError(f"Dictionary CSV exceeds {limits.max_csv_bytes} bytes.") from exc
    except csv.Error as exc:
        raise ValueError(f"Invalid or over-limit dictionary CSV: {exc}") from exc
    finally:
        csv.field_size_limit(old_limit)
    return dictionary
