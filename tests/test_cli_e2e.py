"""End-to-end CLI tests for pbi-translator."""
import tempfile
from pathlib import Path

from pbi_translator.cli import EXIT_PROVIDER, main
from pbi_translator.dictionary import GlobalDictionary

FIXTURE_ROOT = Path(__file__).parent / "fixtures" / "model"


def test_translate_command_generates_both_culture_files():
    """The translate command writes sv-SE.tmdl and en-US.tmdl."""
    original_model = (FIXTURE_ROOT / "model.tmdl").read_text(encoding="utf-8")

    with tempfile.TemporaryDirectory() as tmp_dir:
        exit_code = main([
            "translate",
            str(FIXTURE_ROOT),
            tmp_dir,
            "--cultures", "sv-SE,en-US",
        ])
        assert exit_code == 0

        sv_file = Path(tmp_dir) / "cultures" / "sv-SE.tmdl"
        en_file = Path(tmp_dir) / "cultures" / "en-US.tmdl"
        assert sv_file.exists(), "sv-SE.tmdl was not created"
        assert en_file.exists(), "en-US.tmdl was not created"

        sv_text = sv_file.read_text(encoding="utf-8")
        en_text = en_file.read_text(encoding="utf-8")

        assert "culture sv-SE" in sv_text
        assert "culture en-US" in en_text

        # Swedish: known translations present
        assert 'caption: "Försäljning"' in sv_text
        assert 'caption: "Försäljningsbelopp"' in sv_text

        # English: source text preserved
        assert 'caption: "Sales"' in en_text
        assert 'caption: "Sales Amount"' in en_text

        # Source files must not have been modified
        assert original_model == (FIXTURE_ROOT / "model.tmdl").read_text(encoding="utf-8")


def test_translate_command_accepts_output_flag_and_spaced_cultures():
    with tempfile.TemporaryDirectory() as tmp_dir:
        exit_code = main([
            "translate",
            str(FIXTURE_ROOT),
            "--output", tmp_dir,
            "--cultures", "sv-SE", "en-US",
        ])
        assert exit_code == 0
        assert (Path(tmp_dir) / "cultures" / "sv-SE.tmdl").exists()
        assert (Path(tmp_dir) / "cultures" / "en-US.tmdl").exists()


def test_translate_output_semantic_model_root_writes_into_definition(tmp_path):
    semantic_model = tmp_path / "bpa_results.SemanticModel"
    definition = semantic_model / "definition"
    tables = definition / "tables"
    tables.mkdir(parents=True)
    (semantic_model / "definition.pbism").write_text("{}", encoding="utf-8")
    (definition / "model.tmdl").write_text("model Model\n", encoding="utf-8")
    (tables / "Bpa.tmdl").write_text(
        "table bpa_results\n"
        "\tcolumn workspace_id\n",
        encoding="utf-8",
    )

    exit_code = main([
        "translate",
        str(semantic_model),
        "--output", str(semantic_model),
        "--cultures", "en-US",
        "--preserve-technical-names",
    ])

    assert exit_code == 0
    assert (definition / "cultures" / "en-US.tmdl").exists()
    assert not (semantic_model / "cultures").exists()


def test_translate_command_applies_global_dictionary_csv():
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        dictionary_path = tmp_path / "dictionary.csv"
        dictionary_path.write_text(
            "domain,owner,source_field,sv,en,description,is_master_data,is_active\n"
            "sales,team-a,Sales Amount,Omsättning special,Revenue,Measure caption,false,true\n"
            "sales,team-a,Key Measures,Strategiska mått,Core Metrics,Folder,false,true\n",
            encoding="utf-8",
        )

        exit_code = main([
            "translate",
            str(FIXTURE_ROOT),
            "--output", str(tmp_path / "out"),
            "--dictionary", str(dictionary_path),
            "--cultures", "sv-SE", "en-US",
        ])
        assert exit_code == 0

        sv_text = (tmp_path / "out" / "cultures" / "sv-SE.tmdl").read_text(encoding="utf-8")
        en_text = (tmp_path / "out" / "cultures" / "en-US.tmdl").read_text(encoding="utf-8")
        assert 'caption: "Omsättning special"' in sv_text
        assert "displayFolder: Strategiska mått" in sv_text
        assert 'caption: "Revenue"' in en_text
        assert "displayFolder: Core Metrics" in en_text


def test_translate_command_normalizes_dictionary_separator_variations():
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        dictionary_path = tmp_path / "dictionary.csv"
        dictionary_path.write_text(
            "domain,owner,source_field,sv,en,description,is_master_data,is_active\n"
            "hr,team-a,entitylevel1,Entitetsniva 1,,Column,false,true\n",
            encoding="utf-8",
        )
        model_dir = tmp_path / "model"
        (model_dir / "tables").mkdir(parents=True)
        (model_dir / "model.tmdl").write_text("model Model\n", encoding="utf-8")
        (model_dir / "tables" / "Org.tmdl").write_text(
            "table Org\n"
            "\tcolumn entity_level1\n"
            "\t\tdataType: string\n",
            encoding="utf-8",
        )

        exit_code = main([
            "translate",
            str(model_dir),
            "--output", str(tmp_path / "out"),
            "--dictionary", str(dictionary_path),
            "--dictionary-normalize-separators",
            "--cultures", "sv-SE",
        ])
        assert exit_code == 0

        sv_text = (tmp_path / "out" / "cultures" / "sv-SE.tmdl").read_text(encoding="utf-8")
        assert 'caption: "Entitetsniva 1"' in sv_text


def test_translate_dictionary_only_emits_only_dictionary_backed_items():
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        dictionary_path = tmp_path / "dictionary.csv"
        dictionary_path.write_text(
            "domain,owner,source_field,sv,en,description,is_master_data,is_active\n"
            "sales,team-a,Sales Amount,Omsättning special,,Measure,false,true\n"
            "sales,team-a,Key Measures,Strategiska mått,,Folder,false,true\n",
            encoding="utf-8",
        )

        exit_code = main([
            "translate",
            str(FIXTURE_ROOT),
            "--output", str(tmp_path / "out"),
            "--dictionary", str(dictionary_path),
            "--dictionary-only",
            "--cultures", "sv-SE",
        ])
        assert exit_code == 0

        sv_text = (tmp_path / "out" / "cultures" / "sv-SE.tmdl").read_text(encoding="utf-8")
        assert "table Sales" in sv_text
        assert "table Customer" not in sv_text
        assert 'caption: "Omsättning special"' in sv_text
        assert "displayFolder: Strategiska mått" in sv_text
        assert 'caption: "Försäljning"' not in sv_text
        assert 'caption: "Total kostnad"' not in sv_text


def test_translate_dictionary_only_with_normalized_matching_emits_matched_item():
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        dictionary_path = tmp_path / "dictionary.csv"
        dictionary_path.write_text(
            "domain,owner,source_field,sv,en,description,is_master_data,is_active\n"
            "hr,team-a,entitylevel1,Entitetsniva 1,,Column,false,true\n",
            encoding="utf-8",
        )
        model_dir = tmp_path / "model"
        (model_dir / "tables").mkdir(parents=True)
        (model_dir / "model.tmdl").write_text("model Model\n", encoding="utf-8")
        (model_dir / "tables" / "Org.tmdl").write_text(
            "table Org\n"
            "\tcolumn entity_level1\n"
            "\t\tdataType: string\n",
            encoding="utf-8",
        )

        exit_code = main([
            "translate",
            str(model_dir),
            "--output", str(tmp_path / "out"),
            "--dictionary", str(dictionary_path),
            "--dictionary-only",
            "--dictionary-normalize-separators",
            "--cultures", "sv-SE",
        ])
        assert exit_code == 0

        sv_text = (tmp_path / "out" / "cultures" / "sv-SE.tmdl").read_text(encoding="utf-8")
        assert 'caption: "Entitetsniva 1"' in sv_text
        assert "column entity_level1" in sv_text


def test_translate_dictionary_prefix_replace_preserves_suffix():
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        dictionary_path = tmp_path / "dictionary.csv"
        dictionary_path.write_text(
            "domain,owner,source_field,sv,en,description,is_master_data,is_active\n"
            "hr,team-a,entitylevel1,Entitetsniva 1,,Column,false,true\n",
            encoding="utf-8",
        )
        model_dir = tmp_path / "model"
        (model_dir / "tables").mkdir(parents=True)
        (model_dir / "model.tmdl").write_text("model Model\n", encoding="utf-8")
        (model_dir / "tables" / "Org.tmdl").write_text(
            "table Org\n"
            "\tcolumn entitylevel1_code_description\n"
            "\t\tdataType: string\n",
            encoding="utf-8",
        )

        exit_code = main([
            "translate",
            str(model_dir),
            "--output", str(tmp_path / "out"),
            "--dictionary", str(dictionary_path),
            "--dictionary-normalize-separators",
            "--dictionary-prefix-replace",
            "--dictionary-only",
            "--cultures", "sv-SE",
        ])
        assert exit_code == 0

        sv_text = (tmp_path / "out" / "cultures" / "sv-SE.tmdl").read_text(encoding="utf-8")
        assert 'caption: "Entitetsniva 1_code_description"' in sv_text
        assert "column entitylevel1_code_description" in sv_text


def test_translate_command_applies_fabric_dictionary(monkeypatch):
    captured = {}

    def fake_load_fabric_dictionary(config, cultures):
        captured["config"] = config
        captured["cultures"] = list(cultures)
        return GlobalDictionary(
            entries={
                "sales amount": {"sv-SE": "Omsättning från lakehouse"},
                "key measures": {"sv-SE": "Lakehouse-mått"},
            }
        )

    monkeypatch.setattr("pbi_translator.cli.load_fabric_dictionary", fake_load_fabric_dictionary)
    monkeypatch.setenv("TEST_FABRIC_SECRET", "client-secret")

    with tempfile.TemporaryDirectory() as tmp_dir:
        exit_code = main([
            "translate",
            str(FIXTURE_ROOT),
            "--output", str(Path(tmp_dir) / "out"),
            "--fabric-server", "workspace.datawarehouse.fabric.microsoft.com",
            "--fabric-database", "lakehouse_sql",
            "--fabric-table", "dbo.translation_dictionary",
            "--fabric-client-id", "client-id",
            "--fabric-client-secret-env", "TEST_FABRIC_SECRET",
            "--fabric-active-column", "is_active",
            "--cultures", "sv-SE",
        ])
        assert exit_code == 0

        sv_text = (Path(tmp_dir) / "out" / "cultures" / "sv-SE.tmdl").read_text(encoding="utf-8")
        assert 'caption: "Omsättning från lakehouse"' in sv_text
        assert "displayFolder: Lakehouse-mått" in sv_text
        assert captured["config"].table == "dbo.translation_dictionary"
        assert captured["config"].client_id == "client-id"
        assert captured["config"].client_secret.value == "client-secret"
        assert captured["config"].active_column == "is_active"
        assert captured["cultures"] == ["sv-SE"]


def test_fabric_replace_existing_refreshes_dictionary_on_every_run(monkeypatch, tmp_path):
    translations = iter(["Gammalt värde", "Nytt värde"])
    queries = []

    def fake_load_fabric_dictionary(config, cultures):
        queries.append((config.table, tuple(cultures)))
        return GlobalDictionary(
            entries={"sales amount": {"sv-SE": next(translations)}}
        )

    monkeypatch.setattr("pbi_translator.cli.load_fabric_dictionary", fake_load_fabric_dictionary)
    monkeypatch.setenv("TEST_FABRIC_SECRET", "client-secret")
    output = tmp_path / "out"
    arguments = [
        "translate",
        str(FIXTURE_ROOT),
        "--output", str(output),
        "--fabric-server", "workspace.datawarehouse.fabric.microsoft.com",
        "--fabric-database", "lakehouse_sql",
        "--fabric-table", "dbo.translation_dictionary",
        "--fabric-authentication", "ActiveDirectoryServicePrincipal",
        "--fabric-client-id", "client-id",
        "--fabric-client-secret-env", "TEST_FABRIC_SECRET",
        "--cultures", "sv-SE",
        "--replace-existing",
    ]

    assert main(arguments) == 0
    culture = output / "cultures" / "sv-SE.tmdl"
    assert 'caption: "Gammalt värde"' in culture.read_text(encoding="utf-8")

    assert main(arguments) == 0
    refreshed = culture.read_text(encoding="utf-8")
    assert 'caption: "Nytt värde"' in refreshed
    assert 'caption: "Gammalt värde"' not in refreshed
    assert queries == [
        ("dbo.translation_dictionary", ("sv-SE",)),
        ("dbo.translation_dictionary", ("sv-SE",)),
    ]


def test_translate_command_applies_wide_fabric_dictionary(monkeypatch):
    captured = {}

    def fake_load_fabric_dictionary(config, cultures):
        captured["config"] = config
        captured["cultures"] = list(cultures)
        dictionary = GlobalDictionary(normalize_separators=True)
        dictionary.add_translation("entitylevel1", "sv-SE", "Entitetsniva 1")
        return dictionary

    monkeypatch.setattr("pbi_translator.cli.load_fabric_dictionary", fake_load_fabric_dictionary)
    monkeypatch.setenv("TEST_FABRIC_SECRET", "client-secret")

    with tempfile.TemporaryDirectory() as tmp_dir:
        model_dir = Path(tmp_dir) / "model"
        (model_dir / "tables").mkdir(parents=True)
        (model_dir / "model.tmdl").write_text("model Model\n", encoding="utf-8")
        (model_dir / "tables" / "Org.tmdl").write_text(
            "table Org\n"
            "\tcolumn entity_level1\n"
            "\t\tdataType: string\n",
            encoding="utf-8",
        )

        exit_code = main([
            "translate",
            str(model_dir),
            "--output", str(Path(tmp_dir) / "out"),
            "--fabric-server", "workspace.datawarehouse.fabric.microsoft.com",
            "--fabric-database", "lakehouse_sql",
            "--fabric-table", "dbo.translation_dictionary",
            "--fabric-client-id", "client-id",
            "--fabric-client-secret-env", "TEST_FABRIC_SECRET",
            "--fabric-source-column", "source_field",
            "--fabric-culture-columns", "sv-se=sv", "en-us=en",
            "--fabric-active-column", "is_active",
            "--dictionary-normalize-separators",
            "--cultures", "sv-SE",
        ])
        assert exit_code == 0

        sv_text = (Path(tmp_dir) / "out" / "cultures" / "sv-SE.tmdl").read_text(encoding="utf-8")
        assert 'caption: "Entitetsniva 1"' in sv_text
        assert captured["config"].source_column == "source_field"
        assert captured["config"].culture_columns == {"sv-SE": "sv", "en-US": "en"}
        assert captured["config"].active_column == "is_active"
        assert captured["config"].normalize_separators is True


def test_translate_fabric_requires_explicit_auth_on_non_windows(tmp_path):
    exit_code = main([
        "translate",
        str(FIXTURE_ROOT),
        "--output", str(tmp_path / "out"),
        "--fabric-server", "workspace.datawarehouse.fabric.microsoft.com",
        "--fabric-database", "lakehouse_sql",
        "--fabric-table", "dbo.translation_dictionary",
        "--cultures", "sv-SE",
    ])
    assert exit_code == 3


def test_translate_fabric_provider_failure_preserves_provider_exit_code(
    monkeypatch, tmp_path, capsys
):
    diagnostic = "Fabric SQL connect failed (SQLSTATE 28000): authentication failed."

    def fail_provider(config, cultures):
        raise RuntimeError(diagnostic)

    monkeypatch.setattr("pbi_translator.cli.load_fabric_dictionary", fail_provider)
    monkeypatch.setenv("TEST_FABRIC_SECRET", "client-secret")

    exit_code = main([
        "translate",
        str(FIXTURE_ROOT),
        "--output", str(tmp_path / "out"),
        "--fabric-server", "workspace.datawarehouse.fabric.microsoft.com",
        "--fabric-database", "lakehouse_sql",
        "--fabric-table", "dbo.translation_dictionary",
        "--fabric-authentication", "ActiveDirectoryServicePrincipal",
        "--fabric-client-id", "client-id",
        "--fabric-client-secret-env", "TEST_FABRIC_SECRET",
        "--cultures", "sv-SE",
    ])

    assert exit_code == EXIT_PROVIDER
    assert diagnostic in capsys.readouterr().err


def test_translate_dictionary_only_rejects_missing_external_dictionary(tmp_path):
    exit_code = main([
        "translate",
        str(FIXTURE_ROOT),
        "--output", str(tmp_path / "out"),
        "--dictionary-only",
        "--cultures", "sv-SE",
    ])
    assert exit_code == 3


def test_translate_preserve_technical_names_keeps_unmapped_caption(tmp_path):
    model_dir = tmp_path / "model"
    tables = model_dir / "tables"
    tables.mkdir(parents=True)
    (model_dir / "model.tmdl").write_text("model Model\n", encoding="utf-8")
    (tables / "Bpa.tmdl").write_text(
        "table bpa_results\n"
        "\tcolumn workspace_id\n",
        encoding="utf-8",
    )
    output = tmp_path / "out"

    exit_code = main([
        "translate",
        str(model_dir),
        "--output", str(output),
        "--cultures", "en-US",
        "--preserve-technical-names",
    ])

    assert exit_code == 0
    text = (output / "cultures" / "en-US.tmdl").read_text(encoding="utf-8")
    assert 'caption: "workspace_id"' in text


def test_translate_single_culture():
    with tempfile.TemporaryDirectory() as tmp_dir:
        exit_code = main([
            "translate",
            str(FIXTURE_ROOT),
            tmp_dir,
            "--cultures", "sv-SE",
        ])
        assert exit_code == 0
        assert (Path(tmp_dir) / "cultures" / "sv-SE.tmdl").exists()
        assert not (Path(tmp_dir) / "cultures" / "en-US.tmdl").exists()


def test_translate_missing_input_returns_nonzero(tmp_path):
    exit_code = main([
        "translate",
        str(tmp_path / "nonexistent"),
        "--output", str(tmp_path / "out"),
    ])
    assert exit_code != 0


def test_no_subcommand_returns_nonzero():
    exit_code = main([])
    assert exit_code != 0


def test_translate_invalid_dictionary_returns_nonzero(tmp_path):
    dictionary_path = tmp_path / "dictionary.csv"
    dictionary_path.write_text("bad_column,sv-SE\nSales Amount,Omsättning\n", encoding="utf-8")
    exit_code = main([
        "translate",
        str(FIXTURE_ROOT),
        "--output", str(tmp_path / "out"),
        "--dictionary", str(dictionary_path),
    ])
    assert exit_code != 0


def test_translate_csv_skips_inactive_rows(tmp_path):
    dictionary_path = tmp_path / "dictionary.csv"
    dictionary_path.write_text(
        "domain,owner,source_field,sv,en,description,is_master_data,is_active\n"
        "sales,team-a,Sales Amount,Omsättning special,Revenue,Measure,false,false\n",
        encoding="utf-8",
    )

    exit_code = main([
        "translate",
        str(FIXTURE_ROOT),
        "--output", str(tmp_path / "out"),
        "--dictionary", str(dictionary_path),
        "--cultures", "sv-SE",
    ])

    assert exit_code == 0
    sv_text = (tmp_path / "out" / "cultures" / "sv-SE.tmdl").read_text(encoding="utf-8")
    assert 'caption: "Omsättning special"' not in sv_text


def test_translate_rejects_csv_and_fabric_together(tmp_path):
    dictionary_path = tmp_path / "dictionary.csv"
    dictionary_path.write_text("source,sv-SE\nSales Amount,Omsättning\n", encoding="utf-8")
    exit_code = main([
        "translate",
        str(FIXTURE_ROOT),
        "--output", str(tmp_path / "out"),
        "--dictionary", str(dictionary_path),
        "--fabric-table", "dbo.translation_dictionary",
    ])
    assert exit_code == 3


def test_translate_invalid_utf8_source_returns_nonzero(tmp_path, capsys):
    model_path = tmp_path / "model.tmdl"
    model_path.write_bytes(b"model Test\n\tcaption: \xff\xfe\n")

    exit_code = main([
        "translate",
        str(tmp_path),
        "--output", str(tmp_path / "out"),
    ])

    captured = capsys.readouterr()
    assert exit_code == 3
    assert "not valid UTF-8" in captured.err
    assert "model.tmdl" in captured.err


def test_translate_output_path_blocked_returns_nonzero(tmp_path, capsys):
    blocking_root = tmp_path / "blocked"
    blocking_root.mkdir()
    (blocking_root / "cultures").write_text("not a directory", encoding="utf-8")

    exit_code = main([
        "translate",
        str(FIXTURE_ROOT),
        "--output", str(blocking_root),
    ])

    captured = capsys.readouterr()
    assert exit_code == 7
    assert "Output directory is unsafe" in captured.err


def test_translate_verbose_flag(capsys):
    with tempfile.TemporaryDirectory() as tmp_dir:
        main([
            "translate",
            str(FIXTURE_ROOT),
            tmp_dir,
            "--verbose",
        ])
        captured = capsys.readouterr()
        # verbose output shows file count
        assert "TMDL" in captured.out or "tmdl" in captured.out.lower()
