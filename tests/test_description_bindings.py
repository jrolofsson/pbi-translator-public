"""Description bindings retain caption syntax and independent glossary values."""

import sys
from types import SimpleNamespace

import pytest

from pbi_translator.cli import main
from pbi_translator.dictionary import GlobalDictionary, load_global_dictionary
from pbi_translator.fabric_dictionary import (
    FabricDictionaryConfig,
    SecretValue,
    load_fabric_dictionary,
)
from pbi_translator.limits import Limits
from pbi_translator.parser import TmdlInputError, parse_text
from pbi_translator.translator import translate_object


def test_marker_disambiguation():
    obj = parse_text("table T\n\t/// {{bind:description}}\n\tcolumn C\n")[0]
    assert obj.translation_bindings == {"caption": "description"}
    obj = parse_text("table T\n\t/// {{bind_description:description}}\n\tcolumn C\n")[0]
    assert obj.translation_bindings == {"description": "description"}


@pytest.mark.parametrize(
    "marker",
    [
        "{{bind_description}}",
        "{{bind_description:}}",
        "{{bind_description:   }}",
        "{{bind:description:shared}}",
        "{{bind:description:}}",
    ],
)
@pytest.mark.parametrize("placement", ["comment", "property"])
def test_invalid_description_markers_fail(marker, placement):
    if placement == "comment":
        text = f"table T\n\t/// {marker}\n\tcolumn C\n"
    else:
        text = f'table T\n\tcolumn C\n\t\tdescription: "{marker}"\n'
    with pytest.raises(TmdlInputError, match=r"<memory>:[23]:"):
        parse_text(text)


@pytest.mark.parametrize(
    "marker",
    [
        "{{bind_description:shared}}",
        "{{ BIND_DESCRIPTION : shared }}",
        "{{bind_description:shared-key}}",
        "{{bind_description:shared_key}}",
    ],
)
@pytest.mark.parametrize("placement", ["comment", "property"])
def test_description_marker_requires_and_preserves_explicit_key(marker, placement):
    if placement == "comment":
        text = f"table T\n\t/// {marker}\n\tcolumn C\n"
    else:
        text = f'table T\n\tcolumn C\n\t\tdescription: "{marker}"\n'
    key = marker.split(":", 1)[1].removesuffix("}}").strip()
    obj = parse_text(text)[0]
    assert obj.translation_bindings == {"description": key}
    assert obj.source_description is None


def test_separate_values_conflicts_provenance_and_missing():
    dictionary = GlobalDictionary(normalize_separators=True)
    dictionary.add_translation("shared_key", "sv-SE", "Caption")
    dictionary.add_description("shared_key", "sv-SE", "Long description")
    obj = parse_text(
        "table T\n\t/// {{bind:shared_key}}\n\t/// {{bind_description:shared-key}}\n\tcolumn C\n"
    )[0]
    result = translate_object(obj, "sv-SE", dictionary, dictionary_only=True)
    assert (result.caption, result.description) == ("Caption", "Long description")
    assert dictionary.description_metadata_for("shared_key", "sv-SE")
    assert dictionary.metadata_for("shared_key", "sv-SE")
    with pytest.raises(ValueError, match="Conflicting"):
        dictionary.add_description("shared_key", "sv-SE", "Different")
    dictionary.add_translation("shared_key", "en-US", "English caption")
    with pytest.raises(ValueError, match="description.*shared-key.*en-US"):
        translate_object(obj, "en-US", dictionary, dictionary_only=True)


def test_shared_namespace_description_binding_requires_dictionary_value():
    dictionary = GlobalDictionary()
    dictionary.add_translation("shared", "sv-SE", "Legacy description")
    obj = parse_text('table T\n\tcolumn C\n\t\tdescription: "{{bind_description:shared}}"\n')[0]
    assert translate_object(obj, "sv-SE", dictionary).description == "Legacy description"
    dictionary.configure_descriptions()
    with pytest.raises(ValueError, match="description.*shared.*sv-SE"):
        translate_object(obj, "sv-SE", dictionary)
    obj.source_description = "Original text"
    with pytest.raises(ValueError, match="description.*shared.*en-US"):
        translate_object(obj, "en-US", dictionary)


def test_csv_explicit_description_headers_and_metadata(tmp_path):
    path = tmp_path / "dictionary.csv"
    path.write_text(
        "source,en-US,description,description:en-US,description:sv-SE\n"
        "shared,Caption,Metadata,English description,Svensk beskrivning\n"
    )
    dictionary = load_global_dictionary(path)
    assert dictionary.lookup_description("shared", "en-US") == "English description"
    assert dictionary.lookup_description("shared", "sv-SE") == "Svensk beskrivning"
    assert dictionary.metadata_for("shared", "en-US")[0].description == "Metadata"


def install_provider(monkeypatch, rows, captured):
    class Cursor:
        def execute(self, query, params=None):
            captured["query"], captured["params"] = query, params

        def fetchmany(self, size):
            captured["batch"] = size
            batch, rows[:] = rows[:size], rows[size:]
            return batch

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def cursor(self):
            return Cursor()

    monkeypatch.setitem(
        sys.modules, "pyodbc", SimpleNamespace(connect=lambda *a, **k: Connection())
    )


@pytest.mark.parametrize("wide", [False, True])
def test_fabric_description_only_rows_and_query_contract(monkeypatch, wide):
    captured = {}
    rows = (
        [("shared", None, "English description", "Svensk beskrivning")]
        if wide
        else [("shared", "en-US", None, "English description", "Svensk beskrivning")]
    )
    install_provider(monkeypatch, rows, captured)
    config = FabricDictionaryConfig(
        table="dbo.glossary",
        connection_string=SecretValue("secret"),
        culture_columns={"en-US": "caption"} if wide else None,
        description_columns={"en-US": "description", "sv-SE": "descriptionSvSE"},
        active_column="active",
        limits=Limits(fabric_batch_size=1),
    )
    dictionary = load_fabric_dictionary(config, ["en-US", "sv-SE"])
    assert dictionary.lookup("shared", "en-US") is None
    assert dictionary.lookup_description("shared", "en-US") == "English description"
    assert dictionary.lookup_description("shared", "sv-SE") == "Svensk beskrivning"
    assert "[description], [descriptionSvSE]" in captured["query"]
    assert "[active] = 1" in captured["query"]
    assert captured["batch"] == 1
    assert captured["params"] == (None if wide else ["en-US", "sv-SE"])


def test_cli_csv_production_sequence_preserves_source_and_updates_output(tmp_path):
    model = tmp_path / "model"
    model.mkdir()
    source = (
        "model Model\ntable T\n\t/// {{bind:shared}}\n"
        "\t/// {{bind_description:shared}}\n\tcolumn C\n"
    )
    (model / "model.tmdl").write_text(source)
    dictionary = tmp_path / "dictionary.csv"
    dictionary.write_text(
        "source,en-US,sv-SE,description:en-US,description:sv-SE\n"
        "shared,Caption,Rubrik,English description,Svensk beskrivning\n"
    )
    output = tmp_path / "output"
    args = [
        "translate",
        str(model),
        str(output),
        "--dictionary",
        str(dictionary),
        "--cultures",
        "en-US",
        "sv-SE",
        "--preserve-technical-names",
    ]
    assert main(args) == 0
    for culture, caption, description in [
        ("en-US", "Caption", "English description"),
        ("sv-SE", "Rubrik", "Svensk beskrivning"),
    ]:
        text = (output / "cultures" / f"{culture}.tmdl").read_text()
        assert f'caption: "{caption}"' in text
        assert f"description: {description}" in text
    dictionary.write_text(
        dictionary.read_text().replace("English description", "Updated description")
    )
    assert main([*args, "--replace-existing"]) == 0
    assert "description: Updated description" in (output / "cultures" / "en-US.tmdl").read_text()
    assert (model / "model.tmdl").read_text() == source


@pytest.mark.parametrize(
    "rows",
    [
        [("shared", None, None, None, None)],
        [("shared", "en-US", "Caption", None, None)],
    ],
)
def test_configured_missing_description_does_not_leak_caption(monkeypatch, rows):
    install_provider(monkeypatch, rows, {})
    dictionary = load_fabric_dictionary(
        FabricDictionaryConfig(
            table="glossary",
            connection_string=SecretValue("secret"),
            description_columns={"en-US": "description", "sv-SE": "descriptionSvSE"},
        ),
        ["en-US", "sv-SE"],
    )
    assert dictionary.lookup_description("shared", "en-US") is None


def test_description_sql_identifier_validation(monkeypatch):
    install_provider(monkeypatch, [], {})
    with pytest.raises(ValueError, match="^Invalid SQL identifier.$"):
        load_fabric_dictionary(
            FabricDictionaryConfig(
                table="glossary",
                connection_string=SecretValue("secret"),
                description_columns={"en-US": "SECRET;DROP_TABLE"},
            ),
            ["en-US"],
        )


def test_description_conflicts_are_redacted_and_rows_bounded(monkeypatch):
    rows = [
        ("SECRET_KEY", "en-US", None, "SECRET_FIRST"),
        ("SECRET_KEY", "en-US", None, "SECRET_SECOND"),
    ]
    config = FabricDictionaryConfig(
        table="glossary",
        connection_string=SecretValue("secret"),
        description_columns={"en-US": "description"},
    )
    install_provider(monkeypatch, rows.copy(), {})
    with pytest.raises(ValueError) as error:
        load_fabric_dictionary(config, ["en-US"])
    assert str(error.value) == "Fabric dictionary rows contain conflicting translations."
    config.limits = Limits(max_fabric_rows=1)
    install_provider(monkeypatch, rows.copy(), {})
    with pytest.raises(ValueError, match="exceeds 1 rows"):
        load_fabric_dictionary(config, ["en-US"])


def test_cli_fabric_description_mapping_reaches_provider(monkeypatch, tmp_path):
    model = tmp_path / "model"
    model.mkdir()
    (model / "model.tmdl").write_text(
        "model Model\ntable T\n\tcolumn C\n"
        '\t\tcaption: "{{bind:shared}}"\n'
        '\t\tdescription: "{{bind_description:shared}}"\n'
    )
    captured = {}
    install_provider(
        monkeypatch, [
            ("shared", "en-US", "Caption", "Description", "Beskrivning"),
            ("shared", "sv-SE", "Rubrik", "Description", "Beskrivning"),
        ], captured
    )
    output = tmp_path / "out"
    monkeypatch.setenv("TEST_DESCRIPTION_CONNECTION", "secret")
    assert (
        main(
            [
                "translate",
                str(model),
                str(output),
                "--fabric-table",
                "glossary",
                "--fabric-connection-string-env",
                "TEST_DESCRIPTION_CONNECTION",
                "--fabric-description-columns",
                "en-US=description",
                "sv-SE=descriptionSvSE",
                "--cultures",
                "en-US",
                "sv-SE",
            ]
        )
        == 0
    )
    assert "[descriptionSvSE]" in captured["query"]
    assert "description: Beskrivning" in (output / "cultures" / "sv-SE.tmdl").read_text()


def test_csv_empty_description_columns_disable_legacy_fallback(tmp_path):
    path = tmp_path / "empty.csv"
    path.write_text("source,en-US,description:en-US\nshared,Caption,\n")
    dictionary = load_global_dictionary(path)
    assert dictionary.lookup("shared", "en-US") == "Caption"
    assert dictionary.lookup_description("shared", "en-US") is None


def test_tall_caption_cultures_repeat_descriptions_without_duplicate_warnings(monkeypatch):
    rows = [
        ("shared", "en-US", "Caption", "Description", "Beskrivning"),
        ("shared", "sv-SE", "Rubrik", "Description", "Beskrivning"),
    ]
    install_provider(monkeypatch, rows, {})
    dictionary = load_fabric_dictionary(
        FabricDictionaryConfig(
            table="glossary",
            connection_string=SecretValue("secret"),
            description_columns={"en-US": "description", "sv-SE": "descriptionSvSE"},
        ),
        ["en-US", "sv-SE"],
    )
    assert dictionary.warnings == []
    assert len(dictionary.description_metadata_for("shared", "en-US")) == 2
    assert dictionary.lookup_description("shared", "sv-SE") == "Beskrivning"


@pytest.mark.parametrize("reverse", [False, True])
def test_short_description_comment_reuses_caption_key_in_either_order(reverse):
    markers = ["\t/// {{bind:shared}}\n", "\t/// {{bind_description}}\n"]
    if reverse:
        markers.reverse()
    obj = parse_text("table T\n" + "".join(markers) + "\tcolumn C\n")[0]
    assert obj.translation_bindings == {"caption": "shared", "description": "shared"}
    dictionary = GlobalDictionary()
    dictionary.add_translation("shared", "en-US", "Caption")
    dictionary.add_description("shared", "en-US", "Description")
    properties = translate_object(obj, "en-US", dictionary, dictionary_only=True)
    assert (properties.caption, properties.description) == ("Caption", "Description")


def test_short_description_property_reuses_attached_caption_binding():
    obj = parse_text(
        "table T\n\tcolumn C\n"
        '\t\tcaption: "{{bind:shared}}"\n'
        '\t\tdescription: "{{bind_description}}"\n'
    )[0]
    assert obj.translation_bindings == {"caption": "shared", "description": "shared"}


@pytest.mark.parametrize("separator", ["\n", "\t// unrelated\n", "\t/// unrelated\n"])
def test_short_description_pending_state_cannot_cross_comment_boundaries(separator):
    text = (
        "table T\n\t/// {{bind_description}}\n" + separator + "\t/// {{bind:shared}}\n\tcolumn C\n"
    )
    with pytest.raises(TmdlInputError, match=r"<memory>:2:"):
        parse_text(text)


def test_short_description_does_not_leak_to_next_object_or_override_explicit_key():
    objects = parse_text(
        "table T\n\t/// {{bind:caption_key}}\n"
        "\t/// {{bind_description:description_key}}\n"
        "\t/// {{bind_description}}\n\tcolumn C\n\tcolumn D\n"
    )
    by_name = {obj.name: obj for obj in objects}
    assert by_name["C"].translation_bindings == {
        "caption": "caption_key",
        "description": "description_key",
    }
    assert by_name["D"].translation_bindings == {}
