"""Secure, bounded Fabric SQL dictionary provider."""
from __future__ import annotations

import platform
from dataclasses import dataclass, field
from typing import Iterable

from .dictionary import GlobalDictionary
from .limits import Limits
from .models import DictionaryMetadata


@dataclass(repr=False)
class SecretValue:
    value: str

    def __repr__(self) -> str:
        return "SecretValue(<redacted>)"


@dataclass(repr=False)
class FabricDictionaryConfig:
    table: str
    connection_string: SecretValue | None = None
    server: str | None = None
    database: str | None = None
    driver: str = "ODBC Driver 18 for SQL Server"
    authentication: str | None = None
    client_id: str | None = None
    client_secret: SecretValue | None = None
    timeout: int = 30
    source_column: str = "source_text"
    culture_column: str = "target_culture"
    translation_column: str = "translated_text"
    culture_columns: dict[str, str] | None = None
    active_column: str | None = None
    metadata_columns: dict[str, str] = field(default_factory=dict)
    normalize_separators: bool = False
    prefix_replace: bool = False
    limits: Limits = field(default_factory=Limits)

    def __repr__(self) -> str:
        return (
            f"FabricDictionaryConfig(table={self.table!r}, server={self.server!r}, "
            f"database={self.database!r}, authentication={self.authentication!r}, "
            "connection_string=<redacted>, client_secret=<redacted>)"
        )


def _quote_identifier(identifier: str) -> str:
    parts = [part.strip() for part in identifier.split(".")]
    if not parts or any(
        not part or not part.replace("_", "").isalnum()
        or not (part[0].isalpha() or part[0] == "_") for part in parts
    ):
        raise ValueError(f"Invalid SQL identifier: {identifier!r}")
    return ".".join(f"[{part}]" for part in parts)


def _odbc_value(value: str) -> str:
    if "\x00" in value or "\r" in value or "\n" in value:
        raise ValueError("ODBC attribute values cannot contain NUL or newlines.")
    return "{" + value.replace("}", "}}") + "}"


def _build_connection_string(config: FabricDictionaryConfig) -> str:
    if config.connection_string:
        return (
            config.connection_string.value
            if isinstance(config.connection_string, SecretValue)
            else str(config.connection_string)
        )
    if not config.server or not config.database:
        raise ValueError("Fabric requires a connection-string source or server and database.")
    authentication = config.authentication
    if authentication is None:
        if config.client_id or config.client_secret:
            authentication = "ActiveDirectoryServicePrincipal"
        elif platform.system() == "Windows":
            authentication = "ActiveDirectoryInteractive"
        else:
            raise ValueError(
                "Configure passwordless --fabric-authentication, or provide a client secret "
                "through --fabric-client-secret-env."
            )
    parts = [
        ("Driver", config.driver), ("Server", config.server), ("Database", config.database),
        ("Encrypt", "yes"), ("TrustServerCertificate", "no"),
        ("Authentication", authentication),
    ]
    if authentication == "ActiveDirectoryServicePrincipal":
        if not config.client_id or not config.client_secret:
            raise ValueError(
                "Service principal auth requires client ID and secret environment source."
            )
        secret = (
            config.client_secret.value
            if isinstance(config.client_secret, SecretValue)
            else str(config.client_secret)
        )
        parts.extend([("UID", config.client_id), ("PWD", secret)])
    return ";".join(f"{key}={_odbc_value(value)}" for key, value in parts) + ";"


def _batches(cursor, size: int):
    if not hasattr(cursor, "fetchmany"):
        raise RuntimeError(
            "Fabric ODBC cursor must provide fetchmany(); unbounded fetchall compatibility "
            "is intentionally unsupported."
        )
    while True:
        rows = cursor.fetchmany(size)
        if not rows:
            return
        yield from rows


def load_fabric_dictionary(
    config: FabricDictionaryConfig,
    cultures: Iterable[str],
) -> GlobalDictionary:
    try:
        import pyodbc
    except ImportError as exc:
        raise RuntimeError("Fabric support requires the 'fabric' dependency group.") from exc
    cultures = list(cultures)
    dictionary = GlobalDictionary(
        normalize_separators=config.normalize_separators,
        prefix_replace=config.prefix_replace,
    )
    if not cultures:
        return dictionary
    table = _quote_identifier(config.table)
    source = _quote_identifier(config.source_column)
    active = f" AND {_quote_identifier(config.active_column)} = 1" if config.active_column else ""
    count = 0
    try:
        with pyodbc.connect(_build_connection_string(config), timeout=config.timeout) as connection:
            cursor = connection.cursor()
            if config.culture_columns:
                selected = [item for item in cultures if item in config.culture_columns]
                if not selected:
                    return dictionary
                columns = [_quote_identifier(config.culture_columns[item]) for item in selected]
                # Every interpolated identifier is strictly allow-listed by
                # _quote_identifier; this wide query contains no data values.
                query = (
                    f"SELECT {source}, {', '.join(columns)} "  # noqa: S608  # nosec B608
                    f"FROM {table} WHERE 1 = 1{active}"
                )
                cursor.execute(query)
                rows = _batches(cursor, config.limits.fabric_batch_size)
                for row_number, row in enumerate(rows, 1):
                    count += 1
                    if count > config.limits.max_fabric_rows:
                        raise ValueError(
                            "Fabric dictionary exceeds "
                            f"{config.limits.max_fabric_rows} rows."
                        )
                    if not row or row[0] is None:
                        continue
                    metadata = DictionaryMetadata(source=f"fabric:{config.table}", row=row_number)
                    for index, culture in enumerate(selected, 1):
                        if row[index] is not None:
                            dictionary.add_translation(
                                str(row[0]),
                                culture,
                                str(row[index]),
                                metadata,
                            )
            else:
                culture_column = _quote_identifier(config.culture_column)
                translation = _quote_identifier(config.translation_column)
                placeholders = ", ".join("?" for _ in cultures)
                # Identifiers are strictly allow-listed by
                # _quote_identifier and all culture values remain parameterized.
                query = (
                    f"SELECT {source}, {culture_column}, {translation} "  # noqa: S608  # nosec B608
                    f"FROM {table} WHERE {culture_column} "
                    f"IN ({placeholders}){active}"
                )
                cursor.execute(query, cultures)
                rows = _batches(cursor, config.limits.fabric_batch_size)
                for row_number, row in enumerate(rows, 1):
                    count += 1
                    if count > config.limits.max_fabric_rows:
                        raise ValueError(
                            "Fabric dictionary exceeds "
                            f"{config.limits.max_fabric_rows} rows."
                        )
                    if any(value is None for value in row[:3]):
                        continue
                    dictionary.add_translation(
                        str(row[0]), str(row[1]), str(row[2]),
                        DictionaryMetadata(source=f"fabric:{config.table}", row=row_number),
                    )
    except (ValueError, RuntimeError):
        raise
    except Exception as exc:
        raise RuntimeError(
            "Fabric dictionary query failed; connection details are redacted."
        ) from exc
    return dictionary
