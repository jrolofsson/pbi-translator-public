"""Caption serialization preserves complex values and survives Fabric normalization."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from pbi_translator.dictionary import GlobalDictionary
from pbi_translator.emitter import emit_culture
from pbi_translator.models import ModelInventory, TranslatableObject
from pbi_translator.pipeline import build_generation_plan
from pbi_translator.tmdl import decode_value, encode_value


@pytest.mark.parametrize(
    "value", ["Ordinary Caption", " padded ", 'Net "sales"', "Revenue: net"]
)
def test_fresh_and_merged_captions_share_minimal_encoder(tmp_path, value):
    dictionary = GlobalDictionary()
    # Direct dictionary insertion preserves deliberately empty values for encoder coverage;
    # this is unbound translation, so explicit binding validation is not involved.
    dictionary.entries["caption"] = {"en-US": value}
    inventory = ModelInventory(
        model_obj=TranslatableObject(kind="model", name="M", source_caption="caption"),
        tables=[TranslatableObject(kind="table", name="T")],
    )
    fresh = emit_culture(inventory, "en-US", dictionary)
    expected = "\t\t\tcaption: " + encode_value(value)
    assert expected in fresh.splitlines()
    output = tmp_path / "out"
    (output / "cultures").mkdir(parents=True)
    # Existing quoted ordinary captions must still decode and normalize correctly.
    (output / "cultures" / "en-US.tmdl").write_text(
        'culture en-US\n\ttranslations\n\t\tmodel M\n\t\t\tcaption: '
        + encode_value(value, always_quote=True) + "\n"
    )
    for replace in [False, True]:
        plan = build_generation_plan(
            inventory, output, ["en-US"], dictionary=dictionary, replace_existing=replace
        )
        merged = plan.files[0].content
        assert expected in merged.splitlines()
        raw = next(line.split(": ", 1)[1] for line in merged.splitlines() if "caption:" in line)
        assert decode_value(raw) == value


@pytest.mark.parametrize("replace", [False, True])
def test_cli_rerun_after_fabric_normalization_is_byte_identical(tmp_path, replace):
    model = tmp_path / "model"
    model.mkdir()
    (model / "model.tmdl").write_text(
        'model Model\ntable T\n\tcolumn Ordinary\n\t\tcaption: "Ordinary Caption"\n'
        '\tcolumn Complex\n\t\tcaption: "Revenue: ""net"""\n'
        '\tcolumn Padded\n\t\tcaption: " padded "\n'
    )
    output = tmp_path / "output"
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
    command = [sys.executable, "-m", "pbi_translator", "translate", str(model), str(output),
               "--cultures", "en-US"]
    if replace:
        command.append("--replace-existing")

    def run(*extra):
        result = subprocess.run(  # noqa: S603
            [*command, *extra], env=env, text=True, capture_output=True, check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        return result

    run()
    culture = output / "cultures" / "en-US.tmdl"
    initial = culture.read_text()
    assert "caption: Ordinary Caption" in initial
    assert 'caption: Revenue: "net"' in initial
    assert 'caption: " padded "' in initial
    # Fabric's reported normalization removes only unnecessary quotes. Applying
    # that transformation to new output must already be a no-op.
    normalized = initial.replace('caption: "Ordinary Caption"', "caption: Ordinary Caption")
    assert normalized == initial
    culture.write_text(normalized)
    before = {p.relative_to(output): p.read_bytes()
              for p in output.rglob("*") if p.is_file()}
    diff = run("--dry-run", "--diff")
    assert "--- " not in diff.stdout
    assert "+++ " not in diff.stdout
    run()
    after = {p.relative_to(output): p.read_bytes()
             for p in output.rglob("*") if p.is_file()}
    assert after == before


@pytest.mark.parametrize(
    "value,encoded",
    [
        ("Revenue: Total", "Revenue: Total"),
        ('He said "Hello"', 'He said "Hello"'),
        ('"Hello', '"Hello'),
        ('Hello"', 'Hello"'),
        ('"Hello" World', '"Hello" World'),
        ('"Hello"', '"""Hello"""'),
        ('""', '""""""'),
        ('"', '""""'),
        (" leading", '" leading"'),
        ("trailing ", '"trailing "'),
        ("\tleading", '"\tleading"'),
        ("trailing\t", '"trailing\t"'),
        ("internal\ttab", "internal\ttab"),
        ("", '""'),
    ],
)
def test_microsoft_sdk_observed_value_boundaries(value, encoded):
    """Expectations recorded from Microsoft.AnalysisServices 19.118.3 roundtrips."""
    assert encode_value(value) == encoded
    assert decode_value(encoded) == value
    # Quoted input from previous generator versions remains supported.
    assert decode_value(encode_value(value, always_quote=True)) == value


@pytest.mark.parametrize("raw", ['"Hello', 'Hello"', 'He said "Hello"', "Revenue: Total"])
def test_source_and_generated_input_accept_official_raw_quotes_and_colons(raw):
    from pbi_translator.parser import parse_text
    from pbi_translator.tmdl import validate_generated

    obj = parse_text(f"table T\n\tcaption: {raw}\n")[0]
    assert obj.source_caption == raw
    validate_generated(f"cultureInfo en-US\n\ttranslations\n\t\tmodel M\n"
                       f"\t\t\tcaption: {raw}\n\n", "en-US")


@pytest.mark.parametrize("value", ["line\nbreak", "line\rbreak", "line\r\nbreak", "bad\x01value"])
def test_unsupported_text_fails_before_any_generation_write(tmp_path, value):
    from pbi_translator.cli import main

    model = tmp_path / "model"
    model.mkdir()
    (model / "model.tmdl").write_text("model M\ntable T\n\tcolumn C\n")
    dictionary = tmp_path / "dictionary.csv"
    import csv
    with dictionary.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["source", "en-US"])
        writer.writerow(["C", value])
    output = tmp_path / "out"
    report = tmp_path / "coverage.json"
    args = ["translate", str(model), str(output), "--dictionary", str(dictionary),
            "--cultures", "en-US", "--coverage-json", str(report)]
    for extra in [[], ["--dry-run", "--diff"]]:
        assert main([*args, *extra]) != 0
        assert not output.exists()
        assert not report.exists()


def test_empty_translations_match_microsoft_header_only_layout(tmp_path):
    from pbi_translator.tmdl import validate_generated

    inventory = ModelInventory(
        model_obj=TranslatableObject(kind="model", name="M"),
        tables=[TranslatableObject(kind="table", name="T")],
    )
    text = emit_culture(inventory, "en-US", dictionary_only=True)
    assert text == "cultureInfo en-US\n\n"
    validate_generated(text, "en-US")
    culture = tmp_path / "cultures" / "en-US.tmdl"
    culture.parent.mkdir()
    culture.write_text(text)
    plan = build_generation_plan(inventory, tmp_path, ["en-US"], dictionary_only=True)
    assert plan.files[0].content == text
