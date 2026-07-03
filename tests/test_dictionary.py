import platform
from types import SimpleNamespace

import pytest

from pbi_translator.dictionary import GlobalDictionary
from pbi_translator.fabric_dictionary import (
    FabricDictionaryConfig,
    SecretValue,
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
