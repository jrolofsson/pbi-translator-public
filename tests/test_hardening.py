"""Production-readiness and adversarial regression tests."""
from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from pbi_translator.cli import (
    EXIT_COVERAGE,
    EXIT_INPUT,
    EXIT_OUTPUT,
    EXIT_USAGE,
    main,
)
from pbi_translator.dictionary import GlobalDictionary, load_global_dictionary
from pbi_translator.emitter import emit_culture
from pbi_translator.fabric_dictionary import (
    FabricDictionaryConfig,
    SecretValue,
    _build_connection_string,
    load_fabric_dictionary,
)
from pbi_translator.limits import Limits
from pbi_translator.locale import canonicalize_culture, canonicalize_cultures
from pbi_translator.models import ModelInventory
from pbi_translator.parser import TmdlInputError, build_inventory, parse_text
from pbi_translator.pipeline import build_generation_plan, commit_generation_plan
from pbi_translator.scanner import find_tmdl_files
from pbi_translator.tmdl import decode_name, encode_name, encode_value, validate_generated

FIXTURE = Path(__file__).parent / "fixtures" / "model"


def inventory() -> ModelInventory:
    return build_inventory(find_tmdl_files(FIXTURE))


@pytest.mark.parametrize(
    ("raw", "encoded"),
    [
        ("Sales", "Sales"),
        ("demo-for-semantic-model", "demo-for-semantic-model"),
        ("Sales-Part1", "Sales-Part1"),
        ("A.B", "'A.B'"),
        ("A=B", "'A=B'"),
        ("A:B", "'A:B'"),
        (" white ", "' white '"),
        ("O'Brien", "'O''Brien'"),
        ("", "''"),
        ("Mått", "Mått"),
    ],
)
def test_tmdl_name_encoding_matrix(raw, encoded):
    assert encode_name(raw) == encoded


@pytest.mark.parametrize("raw", ["bad\nname", "bad\tname", "bad\x00name"])
def test_tmdl_name_rejects_controls(raw):
    with pytest.raises(ValueError, match="control"):
        encode_name(raw)


@pytest.mark.parametrize("raw", ["A.B", "A=B", "A:B", "O'Brien", "two words", ""])
def test_tmdl_unquoted_name_rejects_names_that_require_quoting(raw):
    with pytest.raises(ValueError, match="Invalid unquoted"):
        decode_name(raw)


def test_hyphenated_fabric_table_name_parses_and_round_trips_in_generated_tmdl():
    objects = parse_text(
        "model Model\n"
        "table demo-for-semantic-model\n"
        "\tcolumn workspace-id\n"
        "\t\tcaption: Workspace\n"
    )
    inv = ModelInventory(
        model_obj=next(obj for obj in objects if obj.kind == "model"),
        tables=[next(obj for obj in objects if obj.kind == "table")],
        columns=[next(obj for obj in objects if obj.kind == "column")],
    )

    generated = emit_culture(inv, "sv-SE")

    assert "table demo-for-semantic-model" in generated
    assert "column workspace-id" in generated
    validate_generated(generated, "sv-SE")


def test_tmdl_value_encoding_round_trip_validation():
    value = encode_value(' Revenue: "net" ', always_quote=True)
    text = f"culture fr-FR\n\ttranslations\n\t\tmodel Model\n\t\t\tcaption: {value}\n"
    validate_generated(text, "fr-FR")
    assert value == '" Revenue: ""net"" "'


def test_tmdl_validator_accepts_fabric_unquoted_caption():
    text = (
        "cultureInfo sv-SE\n"
        "\ttranslations\n"
        "\t\tmodel Model\n"
        "\t\t\tcaption: Modell\n"
    )
    validate_generated(text, "sv-SE")


def test_hierarchy_level_retains_ancestry_and_emits():
    objects = parse_text(
        "model Model\n"
        "table Sales\n"
        "\thierarchy 'Date.Hierarchy'\n"
        "\t\tlevel 'Fiscal=Year'\n"
        "\t\t\tcaption: Fiscal Year\n"
    )
    inv = ModelInventory()
    for obj in objects:
        if obj.kind == "model":
            inv.model_obj = obj
        else:
            getattr(inv, "hierarchies" if obj.kind == "hierarchy" else obj.kind + "s").append(obj)
    level = inv.levels[0]
    assert level.table_name == "Sales"
    assert level.hierarchy_name == "Date.Hierarchy"
    output = emit_culture(inv, "fr-FR")
    assert "hierarchy 'Date.Hierarchy'" in output
    assert "level 'Fiscal=Year'" in output


def test_duplicate_objects_are_errors(tmp_path):
    first = tmp_path / "one.tmdl"
    second = tmp_path / "two.tmdl"
    first.write_text("model Model\ntable Sales\n", encoding="utf-8")
    second.write_text("table Sales\n", encoding="utf-8")
    with pytest.raises(TmdlInputError, match="TMDL_DUPLICATE_OBJECT"):
        build_inventory([first, second])


@pytest.mark.parametrize(
    ("file_extra", "total_extra", "growth", "message"),
    [(1, 100, 10, "TMDL file exceeds"), (100, 1, 2, "Aggregate TMDL input exceeds")],
)
def test_tmdl_byte_budgets_are_enforced_after_discovery(
    tmp_path, file_extra, total_extra, growth, message
):
    """Recheck the file and aggregate budgets when loading the discovered files."""
    first = tmp_path / "model.tmdl"
    second = tmp_path / "table.tmdl"
    first.write_bytes("model Modellå\n".encode("utf-8"))
    second.write_bytes(b"table Sales\n")
    total = first.stat().st_size + second.stat().st_size
    limits = Limits(
        max_tmdl_file_bytes=max(first.stat().st_size, second.stat().st_size) + file_extra,
        max_tmdl_total_bytes=total + total_extra,
    )
    files = find_tmdl_files(tmp_path, limits)
    with second.open("ab") as handle:
        handle.write(b"\n" * growth)

    with pytest.raises(ValueError, match=message):
        build_inventory(files, limits)


def test_malformed_supported_declaration_is_error():
    with pytest.raises(TmdlInputError, match="unterminated quoted object"):
        parse_text("table T\n\tcolumn 'unterminated\n")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("FR-fr", "fr-FR"), ("zh-hant-tw", "zh-Hant-TW"), ("pt_br", "pt-BR")],
)
def test_culture_canonicalization(raw, expected):
    assert canonicalize_culture(raw) == expected


@pytest.mark.parametrize("raw", ["../sv-SE", "en/US", "x", "en..US", "en\\US"])
def test_culture_rejects_path_or_invalid_values(raw):
    with pytest.raises(ValueError):
        canonicalize_culture(raw)


def test_duplicate_culture_aliases_rejected():
    with pytest.raises(ValueError, match="Duplicate culture aliases"):
        canonicalize_cultures(["fr-fr", "fr-FR"], 10)


def test_dictionary_conflict_reports_both_rows(tmp_path):
    path = tmp_path / "dictionary.csv"
    path.write_text("source,fr-FR\nSales,Ventes\nsales,Chiffre\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r":2.*:3"):
        load_global_dictionary(path)


def test_normalized_dictionary_conflict_is_rejected():
    dictionary = GlobalDictionary(normalize_separators=True)
    dictionary.add_translation("Sales Amount", "fr-FR", "Ventes")
    with pytest.raises(ValueError, match="normalized"):
        dictionary.add_translation("sales_amount", "fr-FR", "Chiffre")


def test_dictionary_metadata_is_retained_in_coverage(tmp_path):
    path = tmp_path / "dictionary.csv"
    path.write_text(
        "domain,owner,source_field,fr-FR,description,is_master_data\n"
        "sales,team-a,Sales,Ventes,Caption,true\n",
        encoding="utf-8",
    )
    dictionary = load_global_dictionary(path)
    plan = build_generation_plan(inventory(), tmp_path / "out", ["fr-FR"], dictionary=dictionary)
    row = plan.coverage["fr-FR"].metadata[0]
    assert row["domain"] == "sales"
    assert row["owner"] == "team-a"
    assert row["is_master_data"] is True


def test_csv_row_and_byte_limits(tmp_path):
    path = tmp_path / "dictionary.csv"
    path.write_text("source,fr-FR\nA,Un\nB,Deux\n", encoding="utf-8")
    with pytest.raises(ValueError, match="rows"):
        load_global_dictionary(path, limits=Limits(max_csv_rows=1))
    with pytest.raises(ValueError, match="bytes"):
        load_global_dictionary(path, limits=Limits(max_csv_bytes=1))


def test_csv_byte_limit_is_enforced_during_read(tmp_path, monkeypatch):
    """Account for bytes added after the descriptor's initial size check."""
    path = tmp_path / "dictionary.csv"
    path.write_bytes("source,sv-SE\r\nCity,Stad\r\n".encode("utf-8-sig"))
    limits = Limits(max_csv_bytes=path.stat().st_size)
    load_global_dictionary(path, limits=limits)

    real_read = os.read
    appended = False

    def read_and_append(fd, count):
        nonlocal appended
        data = real_read(fd, count)
        if not appended:
            appended = True
            with path.open("ab") as handle:
                handle.write(b"Town,Ort\r\n")
        return data

    monkeypatch.setattr(os, "read", read_and_append)
    with pytest.raises(ValueError, match=f"Dictionary CSV exceeds {limits.max_csv_bytes} bytes"):
        load_global_dictionary(path, limits=limits)


def test_dictionary_symlink_is_rejected(tmp_path):
    real = tmp_path / "real.csv"
    real.write_text("source,fr-FR\nSales,Ventes\n", encoding="utf-8")
    link = tmp_path / "dictionary.csv"
    link.symlink_to(real)

    with pytest.raises((OSError, ValueError)):
        load_global_dictionary(link)


def test_odbc_values_are_braced_and_injection_cannot_override_tls():
    config = FabricDictionaryConfig(
        table="dbo.dictionary",
        server="host;TrustServerCertificate=yes",
        database="db}name",
        authentication="ActiveDirectoryServicePrincipal",
        client_id="id;Encrypt=no",
        client_secret=SecretValue("secret;TrustServerCertificate=yes"),
    )
    value = _build_connection_string(config)
    assert "Server={host;TrustServerCertificate=yes}" in value
    assert "Database={db}}name}" in value
    assert "TrustServerCertificate={no}" in value
    assert repr(config) == "FabricDictionaryConfig(<redacted>)"
    assert "secret;Trust" not in repr(config)


@pytest.mark.parametrize("value", ["bad\nvalue", "bad\rvalue", "bad\x00value"])
def test_odbc_rejects_control_injection(value):
    with pytest.raises(ValueError, match="NUL or newlines"):
        _build_connection_string(FabricDictionaryConfig(
            table="dbo.dictionary", server=value, database="db",
            authentication="ActiveDirectoryInteractive",
        ))


def test_fabric_streams_fetchmany_and_enforces_row_limit(monkeypatch):
    calls: list[int] = []

    class Cursor:
        batches = [[("A", "fr-FR", "Un")], [("B", "fr-FR", "Deux")], []]

        def execute(self, query, params=None):
            return self

        def fetchmany(self, size):
            calls.append(size)
            return self.batches.pop(0)

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def cursor(self):
            return Cursor()

    monkeypatch.setitem(
        __import__("sys").modules, "pyodbc",
        SimpleNamespace(connect=lambda *args, **kwargs: Connection()),
    )
    with pytest.raises(ValueError, match="exceeds 1 rows"):
        load_fabric_dictionary(FabricDictionaryConfig(
            table="dbo.dictionary",
            connection_string=SecretValue("Driver={x};"),
            limits=Limits(max_fabric_rows=1, fabric_batch_size=1),
        ), ["fr-FR"])
    assert calls == [1, 1]


def test_fabric_rejects_cursor_without_fetchmany_and_never_calls_fetchall(monkeypatch):
    class Cursor:
        def execute(self, query, params=None):
            return self

        def fetchall(self):
            raise AssertionError("fetchall must never be called")

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def cursor(self):
            return Cursor()

    monkeypatch.setitem(
        __import__("sys").modules, "pyodbc",
        SimpleNamespace(connect=lambda *args, **kwargs: Connection()),
    )
    with pytest.raises(RuntimeError, match="must provide fetchmany"):
        load_fabric_dictionary(FabricDictionaryConfig(
            table="dbo.dictionary",
            connection_string=SecretValue("Driver={x};"),
        ), ["fr-FR"])


def test_legacy_secret_flags_fail_with_migration_guidance(tmp_path, capsys):
    code = main([
        "translate", str(FIXTURE), "--output", str(tmp_path),
        "--fabric-client-secret", "do-not-log-this",
    ])
    output = capsys.readouterr()
    assert code == EXIT_USAGE
    assert "--fabric-client-secret-env" in output.err


def test_empty_input_is_nonzero_and_writes_nothing(tmp_path):
    output = tmp_path / "out"
    assert main(["translate", str(tmp_path), "--output", str(output)]) == EXIT_INPUT
    assert not output.exists()


def test_arbitrary_culture_dictionary_e2e(tmp_path):
    dictionary = tmp_path / "dictionary.csv"
    dictionary.write_text("source,fr-FR\nSales,Ventes\n", encoding="utf-8")
    output = tmp_path / "out"
    code = main([
        "translate", str(FIXTURE), "--output", str(output),
        "--dictionary", str(dictionary), "--cultures", "FR-fr",
    ])
    assert code == 0
    text = (output / "cultures" / "fr-FR.tmdl").read_text(encoding="utf-8")
    assert 'caption: Ventes' in text


def test_dry_run_diff_has_zero_mutation(tmp_path, capsys):
    output = tmp_path / "out"
    report = tmp_path / "coverage.json"
    code = main([
        "translate", str(FIXTURE), "--output", str(output),
        "--cultures", "sv-SE", "--dry-run", "--diff",
        "--coverage-json", str(report),
    ])
    captured = capsys.readouterr()
    assert code == 0
    assert "--- /dev/null" in captured.out
    assert '"sv-SE"' in captured.out
    assert not output.exists()
    assert not report.exists()


def test_coverage_gate_blocks_all_writes(tmp_path):
    output = tmp_path / "out"
    code = main([
        "translate", str(FIXTURE), "--output", str(output),
        "--cultures", "fr-FR", "--min-coverage", "100",
    ])
    assert code == EXIT_COVERAGE
    assert not output.exists()


def test_coverage_policy_is_idempotent_across_unchanged_rerun(tmp_path):
    output = tmp_path / "out"
    report = tmp_path / "coverage.json"
    arguments = [
        "translate", str(FIXTURE), "--output", str(output),
        "--cultures", "sv-SE", "--min-coverage", "50",
        "--coverage-json", str(report),
    ]
    assert main(arguments) == 0
    first = json.loads(report.read_text(encoding="utf-8"))
    assert main(arguments) == 0
    second = json.loads(report.read_text(encoding="utf-8"))
    assert first == second
    assert second["sv-SE"]["percent"] == 54.17
    assert "preserved_existing" not in second["sv-SE"]["counts"]


def test_coverage_policy_failure_writes_neither_culture_nor_report(tmp_path):
    output = tmp_path / "out"
    report = tmp_path / "reports" / "coverage.json"
    code = main([
        "translate", str(FIXTURE), "--output", str(output),
        "--cultures", "fr-FR", "--min-coverage", "100",
        "--coverage-json", str(report),
    ])
    assert code == EXIT_COVERAGE
    assert not output.exists()
    assert not report.exists()


def test_coverage_report_symlink_ancestor_blocks_entire_transaction(tmp_path):
    output = tmp_path / "out"
    actual = tmp_path / "actual-reports"
    actual.mkdir()
    link = tmp_path / "reports"
    link.symlink_to(actual, target_is_directory=True)
    code = main([
        "translate", str(FIXTURE), "--output", str(output),
        "--cultures", "sv-SE", "--coverage-json", str(link / "coverage.json"),
    ])
    assert code == EXIT_OUTPUT
    assert not output.exists()
    assert not (actual / "coverage.json").exists()


def test_default_merge_preserves_existing_value(tmp_path):
    output = tmp_path / "out"
    assert main(["translate", str(FIXTURE), "--output", str(output), "--cultures", "en-US"]) == 0
    path = output / "cultures" / "en-US.tmdl"
    original = path.read_text(encoding="utf-8").replace(
        'caption: Sales Amount', 'caption: Manual Sales Caption'
    )
    path.write_text(original, encoding="utf-8")
    assert main(["translate", str(FIXTURE), "--output", str(output), "--cultures", "en-US"]) == 0
    assert 'caption: Manual Sales Caption' in path.read_text(encoding="utf-8")


def test_replace_existing_changes_manual_value(tmp_path):
    output = tmp_path / "out"
    main(["translate", str(FIXTURE), "--output", str(output), "--cultures", "en-US"])
    path = output / "cultures" / "en-US.tmdl"
    path.write_text(path.read_text(encoding="utf-8").replace(
        'caption: Sales Amount', 'caption: Manual'
    ), encoding="utf-8")
    assert main([
        "translate", str(FIXTURE), "--output", str(output),
        "--cultures", "en-US", "--replace-existing",
    ]) == 0
    assert 'caption: Sales Amount' in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("replace_existing", [False, True])
def test_existing_culture_info_header_is_preserved_during_merge(
    tmp_path, replace_existing
):
    output = tmp_path / "out"
    path = output / "cultures" / "en-US.tmdl"
    path.parent.mkdir(parents=True)
    path.write_text(
        "cultureInfo en-US\n"
        "\ttranslations\n"
        "\t\tmodel Model\n"
        "\t\t\tcaption: \"Existing Model\"\n"
        "\t\t\ttable Sales\n"
        "\t\t\t\tcolumn Amount\n"
        "\t\t\t\t\tcaption: \"Existing Amount\"\n"
        "\t\t\t\t\tdescription: Existing description\n",
        encoding="utf-8",
    )

    plan = build_generation_plan(
        inventory(), output, ["en-US"], replace_existing=replace_existing
    )

    generated = plan.files[0].content
    assert generated.startswith("cultureInfo en-US\n\ttranslations\n")
    if replace_existing:
        assert 'caption: Sales Amount' in generated
        assert "description: Total sales amount" in generated
    else:
        assert 'caption: Existing Amount' in generated
        assert "description: Existing description" in generated
    validate_generated(generated, "en-US")


@pytest.mark.parametrize(
    "declaration",
    [
        "cultureInfo sv-SE",
        "cultureInfo",
        "cultureInfo en-US extra",
        "cultureInfos en-US",
    ],
)
def test_generated_validator_rejects_wrong_or_malformed_culture_info(declaration):
    document = f"{declaration}\n\ttranslations\n"
    with pytest.raises(ValueError, match="unexpected culture declaration"):
        validate_generated(document, "en-US")


def test_unknown_existing_syntax_refuses_without_changes(tmp_path):
    output = tmp_path / "out"
    main(["translate", str(FIXTURE), "--output", str(output), "--cultures", "en-US"])
    path = output / "cultures" / "en-US.tmdl"
    original = path.read_text(encoding="utf-8") + "\tunknown syntax\n"
    path.write_text(original, encoding="utf-8")
    assert main(["translate", str(FIXTURE), "--output", str(output), "--cultures", "en-US"]) != 0
    assert path.read_text(encoding="utf-8") == original


def test_supported_stale_translations_are_preserved(tmp_path):
    output = tmp_path / "out"
    assert main(["translate", str(FIXTURE), "--output", str(output), "--cultures", "en-US"]) == 0
    path = output / "cultures" / "en-US.tmdl"
    stale = (
        "\t\t\ttable 'Retired.Table'\n"
        "\t\t\t\tcaption: \"Retired Manual Caption\"\n\n"
        "\t\t\t\tmeasure 'Old=Measure'\n"
        "\t\t\t\t\tcaption: \"Legacy Measure\"\n"
    )
    path.write_text(path.read_text(encoding="utf-8") + stale, encoding="utf-8")
    assert main(["translate", str(FIXTURE), "--output", str(output), "--cultures", "en-US"]) == 0
    merged = path.read_text(encoding="utf-8")
    assert "table 'Retired.Table'" in merged
    assert 'caption: Retired Manual Caption' in merged
    assert "measure 'Old=Measure'" in merged
    assert 'caption: Legacy Measure' in merged


def test_symlink_destination_is_rejected(tmp_path):
    output = tmp_path / "out"
    cultures = output / "cultures"
    cultures.mkdir(parents=True)
    victim = tmp_path / "victim"
    victim.write_text("safe", encoding="utf-8")
    (cultures / "sv-SE.tmdl").symlink_to(victim)
    code = main(["translate", str(FIXTURE), "--output", str(output), "--cultures", "sv-SE"])
    assert code != 0
    assert victim.read_text(encoding="utf-8") == "safe"


def test_symlink_output_ancestor_is_rejected(tmp_path):
    actual = tmp_path / "actual"
    actual.mkdir()
    link = tmp_path / "linked-output"
    link.symlink_to(actual, target_is_directory=True)
    code = main([
        "translate", str(FIXTURE), "--output", str(link),
        "--cultures", "sv-SE",
    ])
    assert code != 0
    assert not (actual / "cultures" / "sv-SE.tmdl").exists()


def test_symlink_source_is_rejected(tmp_path):
    real = tmp_path / "real.tmdl"
    real.write_text("model Model\n", encoding="utf-8")
    link = tmp_path / "link.tmdl"
    link.symlink_to(real)
    with pytest.raises(ValueError, match="Symlinked source"):
        find_tmdl_files(tmp_path)


def test_generated_size_limit_blocks_write(tmp_path):
    output = tmp_path / "out"
    code = main([
        "translate", str(FIXTURE), "--output", str(output),
        "--max-generated-bytes", "10",
    ])
    assert code != 0
    assert not output.exists()


def test_atomic_commit_rolls_back_previous_replacement(tmp_path, monkeypatch):
    output = tmp_path / "out"
    first = build_generation_plan(inventory(), output, ["sv-SE", "en-US"])
    commit_generation_plan(first)
    before = {
        item.destination: item.destination.read_text(encoding="utf-8") for item in first.files
    }
    second = build_generation_plan(
        inventory(), output, ["sv-SE", "en-US"], replace_existing=True
    )
    calls = 0

    original_replace = __import__("pbi_translator.pipeline", fromlist=["_replace"])._replace

    def failing_replace(directory, source, destination):
        nonlocal calls
        if source.endswith(".tmp"):
            calls += 1
            if calls == 2:
                raise OSError("injected failure")
        return original_replace(directory, source, destination)

    monkeypatch.setattr("pbi_translator.pipeline._replace", failing_replace)
    with pytest.raises(OSError, match="injected"):
        commit_generation_plan(second)
    for path, content in before.items():
        assert path.read_text(encoding="utf-8") == content


def test_directory_swap_is_detected_and_cannot_redirect_commit(tmp_path, monkeypatch):
    output = tmp_path / "out"
    cultures = output / "cultures"
    cultures.mkdir(parents=True)
    plan = build_generation_plan(inventory(), output, ["sv-SE"])
    original_write_temp = __import__(
        "pbi_translator.pipeline", fromlist=["_write_temp"]
    )._write_temp
    swapped = False

    def swapping_write_temp(directory, item):
        nonlocal swapped
        name = original_write_temp(directory, item)
        if not swapped:
            moved = output / "cultures-original"
            cultures.rename(moved)
            cultures.mkdir()
            swapped = True
        return name

    monkeypatch.setattr("pbi_translator.pipeline._write_temp", swapping_write_temp)
    with pytest.raises(ValueError, match="identity changed"):
        commit_generation_plan(plan)
    assert not (cultures / "sv-SE.tmdl").exists()
    assert not (output / "cultures-original" / "sv-SE.tmdl").exists()


def test_coverage_json_is_deterministic(tmp_path):
    report = tmp_path / "coverage.json"
    output = tmp_path / "out"
    assert main([
        "translate", str(FIXTURE), "--output", str(output),
        "--cultures", "sv-SE", "--coverage-json", str(report),
    ]) == 0
    payload = json.loads(report.read_text(encoding="utf-8"))
    assert list(payload) == ["sv-SE"]
    assert "counts" in payload["sv-SE"]


@pytest.mark.parametrize(
    "document",
    [
        "culture en-US\n\ttranslations\n\t\tmodel 'unterminated\n",
        'culture en-US\n\ttranslations\n\t\tmodel Model\n\t\t\tcaption: "bad"escape"\n',
        "culture en-US\n\ttranslations\n\t\tmodel 'bad'junk\n",
        'culture en-US\n\ttranslations\n\t\tmodel Model\n\t\t\tdescription: "bad"value"\n',
    ],
)
def test_generated_validator_rejects_unbalanced_or_non_roundtrippable_quotes(document):
    with pytest.raises(ValueError):
        validate_generated(document, "en-US")
