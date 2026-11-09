import platform
import traceback
from types import SimpleNamespace

import pytest

from pbi_translator.dictionary import GlobalDictionary
from pbi_translator.fabric_dictionary import (
    FabricDictionaryConfig,
    SecretValue,
    _extract_sqlstate,
    _provider_failure_message,
    load_fabric_dictionary,
)


def test_global_dictionary_add_translation_is_case_insensitive():
    dictionary = GlobalDictionary()
    dictionary.add_translation("Sales Amount", "sv-SE", "Omsättning special")

    assert dictionary.lookup("sales amount", "sv-SE") == "Omsättning special"


def test_global_dictionary_normalizes_separator_variations():
    dictionary = GlobalDictionary(normalize_separators=True)
    dictionary.add_translation("entitylevel1", "sv-SE", "Entitetsniva 1")

    assert dictionary.lookup("entity_level1", "sv-SE") == "Entitetsniva 1"
    assert dictionary.lookup("entity-level1", "sv-SE") == "Entitetsniva 1"
    assert dictionary.lookup("entity level1", "sv-SE") == "Entitetsniva 1"


def test_global_dictionary_prefix_replace_preserves_suffix():
    dictionary = GlobalDictionary(normalize_separators=True, prefix_replace=True)
    dictionary.add_translation("entitylevel1", "sv-SE", "Entitetsniva 1")

    assert (
        dictionary.lookup("entitylevel1_code_description", "sv-SE")
        == "Entitetsniva 1_code_description"
    )


def test_load_fabric_dictionary_maps_rows(monkeypatch):
    captured = {}

    class FakeCursor:
        rows = [
            ("Sales Amount", "sv-SE", "Omsättning special"),
            ("Sales Amount", "en-US", "Revenue"),
        ]

        def execute(self, query, params=None):
            captured["query"] = query
            captured["params"] = list(params) if params is not None else None
            return self

        def fetchmany(self, size):
            rows, self.rows = self.rows[:size], self.rows[size:]
            return rows

    class FakeConnection:
        def cursor(self):
            return FakeCursor()

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    fake_pyodbc = SimpleNamespace(
        connect=lambda connection_string, timeout: captured.update(
            {"connection_string": connection_string, "timeout": timeout}
        )
        or FakeConnection()
    )
    monkeypatch.setitem(__import__("sys").modules, "pyodbc", fake_pyodbc)

    dictionary = load_fabric_dictionary(
        FabricDictionaryConfig(
            server="workspace.datawarehouse.fabric.microsoft.com",
            database="lakehouse_sql",
            table="dbo.translation_dictionary",
            authentication="ActiveDirectoryServicePrincipal",
            client_id="client-id",
            client_secret=SecretValue("client-secret"),
            active_column="is_active",
        ),
        ["sv-SE", "en-US"],
    )

    assert dictionary.lookup("Sales Amount", "sv-SE") == "Omsättning special"
    assert dictionary.lookup("Sales Amount", "en-US") == "Revenue"
    assert "[dbo].[translation_dictionary]" in captured["query"]
    assert captured["params"] == ["sv-SE", "en-US"]
    assert "Authentication={ActiveDirectoryServicePrincipal};" in captured["connection_string"]
    assert "UID={client-id};" in captured["connection_string"]
    assert "PWD={client-secret};" in captured["connection_string"]
    assert captured["timeout"] == 30


def test_load_fabric_dictionary_maps_wide_schema_rows(monkeypatch):
    captured = {}

    class FakeCursor:
        rows = [("entitylevel1", "Entitetsniva 1", "Entity Level 1")]

        def execute(self, query, params=None):
            captured["query"] = query
            captured["params"] = list(params) if params is not None else None
            return self

        def fetchmany(self, size):
            rows, self.rows = self.rows[:size], self.rows[size:]
            return rows

    class FakeConnection:
        def cursor(self):
            return FakeCursor()

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    fake_pyodbc = SimpleNamespace(connect=lambda connection_string, timeout: FakeConnection())
    monkeypatch.setitem(__import__("sys").modules, "pyodbc", fake_pyodbc)

    dictionary = load_fabric_dictionary(
        FabricDictionaryConfig(
            connection_string="Driver={ODBC Driver 18 for SQL Server};Server=x;",
            table="dbo.translation_dictionary",
            source_column="source_field",
            culture_columns={"sv-SE": "sv", "en-US": "en"},
            active_column="is_active",
            normalize_separators=True,
        ),
        ["sv-SE", "en-US"],
    )

    assert dictionary.lookup("entity_level1", "sv-SE") == "Entitetsniva 1"
    assert dictionary.lookup("entity_level1", "en-US") == "Entity Level 1"
    assert "[source_field]" in captured["query"]
    assert "[sv]" in captured["query"]
    assert "[en]" in captured["query"]
    assert "[is_active] = 1" in captured["query"]
    assert captured["params"] is None


def test_load_fabric_dictionary_rejects_invalid_identifier():
    with pytest.raises(ValueError, match="Invalid SQL identifier"):
        load_fabric_dictionary(
            FabricDictionaryConfig(
                connection_string="Driver={ODBC Driver 18 for SQL Server};Server=x;",
                table="dbo.translation_dictionary;DROP TABLE bad",
            ),
            ["sv-SE"],
        )


def test_load_fabric_dictionary_requires_explicit_auth_on_non_windows(monkeypatch):
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    with pytest.raises(ValueError, match="Configure passwordless"):
        load_fabric_dictionary(
            FabricDictionaryConfig(
                server="workspace.datawarehouse.fabric.microsoft.com",
                database="lakehouse_sql",
                table="dbo.translation_dictionary",
            ),
            ["sv-SE"],
        )


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (Exception("28000", "raw text"), "28000"),
        (Exception(("IM002", "raw text")), "IM002"),
        (Exception("08ABC"), "08ABC"),
        (Exception("FA123"), "FA123"),
    ],
)
def test_sqlstate_extraction_accepts_only_known_shapes(error, expected):
    assert _extract_sqlstate(error) == expected


@pytest.mark.parametrize(
    "error",
    [
        Exception(),
        Exception("2800"),
        Exception("280000"),
        Exception("2800-"),
        Exception("28000 trailing raw text"),
        Exception("[28000] raw text"),
        Exception("hy000"),
        Exception(("28000 trailing", "raw text")),
        Exception(7, "28000"),
    ],
)
def test_sqlstate_extraction_rejects_malformed_or_unknown_arg_shapes(error):
    assert _extract_sqlstate(error) is None


@pytest.mark.parametrize(
    ("sqlstate", "classification"),
    [
        ("IM002", "ODBC driver unavailable"),
        ("IM003", "ODBC driver unavailable"),
        ("08001", "network or timeout failure"),
        ("08ABC", "network or timeout failure"),
        ("HYT00", "network or timeout failure"),
        ("HYT01", "network or timeout failure"),
        ("28000", "authentication failed"),
        ("FA123", "authentication failed"),
        ("3D000", "authorization or database failure"),
        ("42501", "authorization or database failure"),
        ("42S02", "object or query failure"),
        ("42S22", "object or query failure"),
        ("37000", "object or query failure"),
        ("42000", "object or query failure"),
        ("ZZ999", "no safe provider detail is available"),
    ],
)
@pytest.mark.parametrize("phase", ["connect", "query"])
def test_provider_failure_classification_is_canned(sqlstate, classification, phase):
    sentinel = "RAW_ODBC_MESSAGE_MUST_NOT_APPEAR"
    message = _provider_failure_message(Exception(sqlstate, sentinel), phase)

    assert message.startswith(f"Fabric SQL {phase} failed (SQLSTATE {sqlstate})")
    assert classification in message
    assert sentinel not in message


@pytest.mark.parametrize(
    "error",
    [Exception(), Exception("[28000] RAW_ODBC_MESSAGE_MUST_NOT_APPEAR")],
)
def test_provider_failure_without_safe_state_is_generic_and_redacted(error):
    sentinel = "RAW_ODBC_MESSAGE_MUST_NOT_APPEAR"
    message = _provider_failure_message(error, "connect")

    assert message.startswith("Fabric SQL connect failed:")
    assert "SQLSTATE" not in message
    assert "no safe provider detail is available" in message
    assert sentinel not in message


def test_connect_failure_traceback_and_config_repr_are_fully_redacted(monkeypatch):
    sentinels = {
        "server": "SENTINEL_SERVER",
        "database": "SENTINEL_DATABASE",
        "table": "SENTINEL_TABLE",
        "client_id": "SENTINEL_CLIENT_ID",
        "secret": "SENTINEL_SECRET",
        "message": "SENTINEL_RAW_ODBC_MESSAGE",
    }
    config = FabricDictionaryConfig(
        server=sentinels["server"],
        database=sentinels["database"],
        table=sentinels["table"],
        authentication="ActiveDirectoryServicePrincipal",
        client_id=sentinels["client_id"],
        client_secret=SecretValue(sentinels["secret"]),
    )

    def fail_connect(*args, **kwargs):
        raise RuntimeError("28000", " ".join(sentinels.values()))

    monkeypatch.setitem(
        __import__("sys").modules,
        "pyodbc",
        SimpleNamespace(connect=fail_connect),
    )

    with pytest.raises(RuntimeError) as captured:
        load_fabric_dictionary(config, ["sv-SE"])

    rendered = "".join(
        traceback.format_exception(captured.type, captured.value, captured.tb)
    )
    assert "Fabric SQL connect failed (SQLSTATE 28000)" in rendered
    assert captured.value.__cause__ is None
    assert captured.value.__suppress_context__ is True
    assert repr(config) == "FabricDictionaryConfig(<redacted>)"
    for sentinel in sentinels.values():
        assert sentinel not in str(captured.value)
        assert sentinel not in repr(captured.value)
        assert sentinel not in repr(captured.value.args)
        assert sentinel not in rendered
        assert sentinel not in repr(config)


@pytest.mark.parametrize("failures", [0, 1, 3, 4])
def test_transient_connection_retries_with_exponential_backoff(monkeypatch, failures):
    calls = []
    delays = []

    class Cursor:
        def execute(self, *args):
            return self

        def fetchmany(self, size):
            return []

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def cursor(self):
            return Cursor()

    def connect(connection_string, timeout):
        calls.append((connection_string, timeout))
        if len(calls) <= failures:
            raise RuntimeError("08S01", "SENTINEL_SECRET")
        return Connection()

    monkeypatch.setitem(__import__("sys").modules, "pyodbc", SimpleNamespace(connect=connect))
    monkeypatch.setattr("pbi_translator.fabric_dictionary.time.sleep", delays.append)
    config = FabricDictionaryConfig(connection_string=SecretValue("secret"), table="dictionary")
    if failures == 4:
        with pytest.raises(RuntimeError, match="Fabric SQL connect failed") as captured:
            load_fabric_dictionary(config, ["sv-SE"])
        assert "SENTINEL_SECRET" not in str(captured.value)
    else:
        load_fabric_dictionary(config, ["sv-SE"])
    assert len(calls) == min(failures + 1, 4)
    assert all(call == ("secret", 30) for call in calls)
    assert delays == [1, 2, 4][:min(failures, 3)]


@pytest.mark.parametrize("state", ["28000", "IM002", "bad state", "HYT02"])
def test_nontransient_connection_failure_is_not_retried(monkeypatch, state):
    calls = []

    def connect(*args, **kwargs):
        calls.append(1)
        raise RuntimeError(state, "failure")

    monkeypatch.setitem(__import__("sys").modules, "pyodbc", SimpleNamespace(connect=connect))
    monkeypatch.setattr(
        "pbi_translator.fabric_dictionary.time.sleep", lambda _: pytest.fail("slept")
    )
    with pytest.raises(RuntimeError, match="Fabric SQL connect failed"):
        load_fabric_dictionary(
            FabricDictionaryConfig(connection_string=SecretValue("secret"), table="dictionary"),
            ["sv-SE"],
        )
    assert len(calls) == 1


def test_execute_failure_is_query_phase_and_redacts_raw_error(monkeypatch):
    sentinel = "SENTINEL_EXECUTE_MESSAGE"

    class Cursor:
        def execute(self, query, params=None):
            raise ValueError("42S02", sentinel)

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def cursor(self):
            return Cursor()

    monkeypatch.setitem(
        __import__("sys").modules,
        "pyodbc",
        SimpleNamespace(connect=lambda *args, **kwargs: Connection()),
    )

    with pytest.raises(RuntimeError) as captured:
        load_fabric_dictionary(
            FabricDictionaryConfig(
                connection_string=SecretValue("SENTINEL_CONNECTION_STRING"),
                table="sentinel_table",
            ),
            ["sv-SE"],
        )

    assert "Fabric SQL query failed (SQLSTATE 42S02)" in str(captured.value)
    assert "object or query failure" in str(captured.value)
    assert sentinel not in str(captured.value)
    assert captured.value.__cause__ is None
    assert captured.value.__suppress_context__ is True


def test_invalid_identifier_does_not_echo_input(monkeypatch):
    sentinel = "SENTINEL_TABLE;DROP_TABLE"
    monkeypatch.setitem(
        __import__("sys").modules,
        "pyodbc",
        SimpleNamespace(connect=lambda *args, **kwargs: None),
    )

    with pytest.raises(ValueError) as captured:
        load_fabric_dictionary(
            FabricDictionaryConfig(
                connection_string=SecretValue("SENTINEL_CONNECTION_STRING"),
                table=sentinel,
            ),
            ["sv-SE"],
        )

    assert str(captured.value) == "Invalid SQL identifier."
    assert sentinel not in str(captured.value)


def test_fabric_metadata_provenance_does_not_expose_table(monkeypatch):
    class Cursor:
        rows = [[("Sales", "sv-SE", "Försäljning")], []]

        def execute(self, query, params=None):
            return self

        def fetchmany(self, size):
            return self.rows.pop(0)

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def cursor(self):
            return Cursor()

    monkeypatch.setitem(
        __import__("sys").modules,
        "pyodbc",
        SimpleNamespace(connect=lambda *args, **kwargs: Connection()),
    )
    table = "sentinel_private_table"

    dictionary = load_fabric_dictionary(
        FabricDictionaryConfig(
            connection_string=SecretValue("SENTINEL_CONNECTION_STRING"),
            table=table,
        ),
        ["sv-SE"],
    )

    metadata = dictionary.metadata_for("Sales", "sv-SE")
    assert metadata[0].source == "fabric"
    assert table not in repr(metadata)


def test_conflicting_fabric_rows_do_not_expose_table_provenance(monkeypatch):
    class Cursor:
        rows = [
            [
                ("Sales", "sv-SE", "Försäljning"),
                ("Sales", "sv-SE", "Omsättning"),
            ],
            [],
        ]

        def execute(self, query, params=None):
            return self

        def fetchmany(self, size):
            return self.rows.pop(0)

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def cursor(self):
            return Cursor()

    monkeypatch.setitem(
        __import__("sys").modules,
        "pyodbc",
        SimpleNamespace(connect=lambda *args, **kwargs: Connection()),
    )
    table = "sentinel_private_table"

    with pytest.raises(ValueError) as captured:
        load_fabric_dictionary(
            FabricDictionaryConfig(
                connection_string=SecretValue("SENTINEL_CONNECTION_STRING"),
                table=table,
            ),
            ["sv-SE"],
        )

    assert str(captured.value) == "Fabric dictionary rows contain conflicting translations."
    assert table not in str(captured.value)
