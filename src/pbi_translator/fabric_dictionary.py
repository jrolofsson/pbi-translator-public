"""Secure, bounded Fabric SQL dictionary provider.

@decision DEC-FABRIC-001
@title Expose only classified Fabric SQL diagnostics
@status accepted
@rationale Raw provider errors and configuration values can contain credentials or topology.
"""
from __future__ import annotations

import platform
import re
from dataclasses import dataclass, field
from typing import Iterable, Literal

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
        return "FabricDictionaryConfig(<redacted>)"


_SQLSTATE = re.compile(r"[A-Z0-9]{5}")


class _FabricDataError(ValueError):
    """A safe dictionary validation error created by this module."""


class _FabricCursorContractError(RuntimeError):
    """A safe cursor contract error created by this module."""


def _extract_sqlstate(exc: BaseException) -> str | None:
    """Extract only a strictly formed SQLSTATE from known DB-API argument shapes."""

    if not exc.args:
        return None
    first = exc.args[0]
    candidate: object = first
    if isinstance(first, tuple) and first:
        candidate = first[0]
    if not isinstance(candidate, str) or _SQLSTATE.fullmatch(candidate) is None:
        return None
    return candidate


def _provider_failure_message(
    exc: BaseException,
    phase: Literal["connect", "query"],
) -> str:
    """Return a canned diagnostic without rendering any provider or config value."""

    sqlstate = _extract_sqlstate(exc)
    prefix = f"Fabric SQL {phase} failed"
    state = f" (SQLSTATE {sqlstate})" if sqlstate else ""
    if sqlstate in {"IM002", "IM003"}:
        return (
            f"{prefix}{state}: ODBC driver unavailable. Install and register Microsoft "
            "ODBC Driver 18 for SQL Server."
        )
    if sqlstate and (sqlstate.startswith("08") or sqlstate in {"HYT00", "HYT01"}):
        return (
            f"{prefix}{state}: network or timeout failure. Verify endpoint reachability, "
            "DNS, firewall rules, and timeout settings."
        )
    if sqlstate == "28000" or (sqlstate and sqlstate.startswith("FA")):
        return (
            f"{prefix}{state}: authentication failed. Verify the service-principal "
            "credentials and Microsoft Entra authentication configuration."
        )
    if sqlstate in {"3D000", "42501"}:
        return (
            f"{prefix}{state}: authorization or database failure. Verify the database "
            "selection and grant the service principal access to the Fabric item."
        )
    if sqlstate in {"42S02", "42S22", "37000", "42000"}:
        return (
            f"{prefix}{state}: object or query failure. Verify the configured table and "
            "column identifiers and their SQL permissions."
        )
    return (
        f"{prefix}{state}: no safe provider detail is available. Verify the Fabric SQL "
        "configuration; raw provider diagnostics are intentionally hidden."
    )


def _quote_identifier(identifier: str) -> str:
    parts = [part.strip() for part in identifier.split(".")]
    if not parts or any(
        not part or not part.replace("_", "").isalnum()
        or not (part[0].isalpha() or part[0] == "_") for part in parts
    ):
        raise ValueError("Invalid SQL identifier.")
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
        raise _FabricCursorContractError(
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
    connection_string = _build_connection_string(config)
    count = 0
    phase: Literal["connect", "query"] = "connect"
    try:
        with pyodbc.connect(connection_string, timeout=config.timeout) as connection:
            phase = "query"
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
                        raise _FabricDataError(
                            "Fabric dictionary exceeds "
                            f"{config.limits.max_fabric_rows} rows."
                        )
                    if not row or row[0] is None:
                        continue
                    metadata = DictionaryMetadata(source="fabric", row=row_number)
                    for index, culture in enumerate(selected, 1):
                        if row[index] is not None:
                            try:
                                dictionary.add_translation(
                                    str(row[0]),
                                    culture,
                                    str(row[index]),
                                    metadata,
                                )
                            except ValueError:
                                raise _FabricDataError(
                                    "Fabric dictionary rows contain conflicting translations."
                                ) from None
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
                        raise _FabricDataError(
                            "Fabric dictionary exceeds "
                            f"{config.limits.max_fabric_rows} rows."
                        )
                    if any(value is None for value in row[:3]):
                        continue
                    try:
                        dictionary.add_translation(
                            str(row[0]), str(row[1]), str(row[2]),
                            DictionaryMetadata(source="fabric", row=row_number),
                        )
                    except ValueError:
                        raise _FabricDataError(
                            "Fabric dictionary rows contain conflicting translations."
                        ) from None
    except (_FabricDataError, _FabricCursorContractError):
        raise
    except Exception as exc:
        raise RuntimeError(_provider_failure_message(exc, phase)) from None
    return dictionary
