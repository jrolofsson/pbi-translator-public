"""Strict binding contracts and real CLI transactions leave failed output untouched."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from pbi_translator.dictionary import GlobalDictionary
from pbi_translator.parser import TmdlInputError, parse_text
from pbi_translator.translator import translate_object


@pytest.mark.parametrize(
    "text,line",
    [
        ("table T\n\t/// {{bind:key}}\n\t/// {{bind:description:key}}\n\tcolumn C", 3),
        ("table T\n\t/// {{bind:key}}", 2),
        ("/// {{bind:first}}\n/// {{bind:second}}\ntable T", 2),
        ('table T\n\tcaption: "{{bind:first}}"\n\tcaption: "{{bind:second}}"', 3),
        ("table T {{bind:key}}", 1),
        ("table T\n\t/// {{bind:key}}\ncolumn C", 2),
        ("table T\n\t/// {{bind:key}}\n\tdataType: string", 2),
        ("table T\n\t// {{bind:key}}\n\tcolumn C", 2),
        ("table T\n\tannotation binding = {{bind:key}}", 2),
        ("table T\n\t/// {{bind:}}\n\tcolumn C", 2),
        ("table T\n\t/// {{bind:key}\n\tcolumn C", 2),
        ('table T\n\tdescription: "prefix {{bind:key}}"', 2),
    ],
)
def test_invalid_or_unattached_directives_report_source(text, line):
    with pytest.raises(TmdlInputError, match=rf"model.tmdl:{line}:"):
        parse_text(text, "model.tmdl")


def test_ordinary_binding_prose_is_unchanged():
    obj = parse_text("/// binding notes\ntable T\n\tdescription: ordinary binding prose")[0]
    assert obj.source_description == "ordinary binding prose"
    assert obj.translation_bindings == {}


@pytest.mark.parametrize("property_name", ["caption", "description", "displayFolder"])
@pytest.mark.parametrize("preserve", [False, True])
@pytest.mark.parametrize("missing", ["dictionary", "key", "culture", "blank", "prefix"])
def test_explicit_properties_require_complete_nonblank_dictionary_value(
    property_name, preserve, missing
):
    marker = (
        "bind_description:key" if property_name == "description" else f"bind:{property_name}:key"
    )
    obj = parse_text(f"/// {{{{{marker}}}}}\ntable T\n")[0]
    obj.source_caption = obj.source_description = obj.source_display_folder = "Original"
    dictionary = GlobalDictionary(prefix_replace=True)
    dictionary.configure_descriptions()
    namespace = dictionary.descriptions if property_name == "description" else dictionary
    assert namespace is not None
    if missing == "culture":
        namespace.add_translation("key", "sv-SE", "Value")
    elif missing == "blank":
        namespace.entries["key"] = {"en-US": "   "}
    elif missing == "prefix":
        obj.translation_bindings[property_name] = "key-suffix"
        namespace.add_translation("key", "en-US", "Value")
    with pytest.raises(ValueError, match=rf"table 'T'.*{property_name}.*key.*en-US"):
        translate_object(
            obj, "en-US", None if missing == "dictionary" else dictionary,
            preserve_technical_names=preserve,
        )


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    """Invoke the real module entry point with this checkout's source tree."""
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
    return subprocess.run(  # noqa: S603
        [sys.executable, "-m", "pbi_translator", *args],
        env=env, cwd=Path(__file__).resolve().parents[1],
        text=True, capture_output=True, check=False,
    )


@pytest.mark.parametrize("failure", ["caption", "description", "invalid", "no_dictionary"])
@pytest.mark.parametrize("dry_run", [False, True])
def test_cli_failure_is_transactional_across_cultures_and_artifacts(tmp_path, failure, dry_run):
    model = tmp_path / "model"
    model.mkdir()
    caption = "/// {{bind:shared}}\n"
    description = "/// {{bind_description:shared}}\n" if failure == "description" else ""
    if failure == "invalid":
        description = "/// {{bind:description:shared}}\n"
    source = "model Model\n" + caption + description + "table T\n\tcolumn C\n"
    (model / "model.tmdl").write_text(source)
    dictionary = tmp_path / "dictionary.csv"
    dictionary.write_text(
        "source,en-US,sv-SE,description:en-US,description:sv-SE\n"
        + ("shared,English,,Description,Beskrivning\n" if failure == "caption"
           else "shared,English,Svenska,Description,\n")
    )
    output = tmp_path / "out"
    cultures = output / "cultures"
    cultures.mkdir(parents=True)
    (cultures / "en-US.tmdl").write_text('culture en-US\n\ttranslations\n')
    (cultures / "sv-SE.tmdl").write_text('culture sv-SE\n\ttranslations\n')
    report = output / "coverage.json"
    report.write_text("original coverage")
    before = {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    args = ["translate", str(model), str(output), "--cultures", "en-US", "sv-SE",
            "--coverage-json", str(report)]
    if failure != "no_dictionary":
        args.extend(["--dictionary", str(dictionary)])
    if dry_run:
        args.extend(["--dry-run", "--diff"])
    result = run_cli(*args)
    assert result.returncode != 0, result.stdout + result.stderr
    assert ("binding" in result.stderr and "model.tmdl:" in result.stderr), result.stderr
    if failure != "invalid":
        assert "shared" in result.stderr
        assert ("en-US" if failure == "no_dictionary" else "sv-SE") in result.stderr
    after = {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert after == before


def test_cli_valid_caption_description_and_folder_bindings(tmp_path):
    model = tmp_path / "model"
    model.mkdir()
    (model / "model.tmdl").write_text(
        "model Model\n/// {{bind:shared}}\n/// {{bind_description}}\n"
        "/// {{bind:displayFolder:folder}}\ntable T\n\tcolumn C\n"
    )
    dictionary = tmp_path / "dictionary.csv"
    dictionary.write_text(
        "source,en-US,sv-SE,description:en-US,description:sv-SE\n"
        "shared,English,Svenska,Description,Beskrivning\nfolder,Folder,Mapp,,\n"
    )
    output = tmp_path / "out"
    result = run_cli("translate", str(model), str(output), "--dictionary", str(dictionary),
                     "--cultures", "en-US", "sv-SE")
    assert result.returncode == 0, result.stdout + result.stderr
    text = (output / "cultures" / "sv-SE.tmdl").read_text()
    assert 'caption: Svenska' in text
    assert "description: Beskrivning" in text
    assert "displayFolder: Mapp" in text


@pytest.mark.parametrize("dictionary_only", [False, True])
@pytest.mark.parametrize("culture", ["en-US", "sv-SE"])
def test_unbound_display_folder_never_uses_caption_dictionary_or_builtin(culture, dictionary_only):
    obj = next(o for o in parse_text(
        "table T\n\t/// {{bind:belopp}}\n\tcolumn belopp\n\t\tdisplayFolder: Belopp\n"
    ) if o.kind == "column")
    dictionary = GlobalDictionary()
    dictionary.add_translation("belopp", culture, "transaction")
    props = translate_object(obj, culture, dictionary, dictionary_only=dictionary_only)
    assert props.caption == "transaction"
    assert props.display_folder is None


@pytest.mark.parametrize("marker", ["bind_display_folder:folder", "bind:displayFolder:folder"])
@pytest.mark.parametrize("placement", ["comment", "property"])
def test_explicit_display_folder_binding(marker, placement):
    source = (f"/// {{{{{marker}}}}}\ntable T\n" if placement == "comment" else
              f'table T\n\tdisplayFolder: "{{{{{marker}}}}}"\n')
    obj = parse_text(source)[0]
    dictionary = GlobalDictionary()
    dictionary.add_translation("folder", "en-US", "Transactions")
    assert translate_object(obj, "en-US", dictionary).display_folder == "Transactions"
    with pytest.raises(ValueError, match="displayFolder.*folder"):
        translate_object(obj, "sv-SE", dictionary)


def test_cli_folder_binding_is_explicit(tmp_path):
    model = tmp_path / "model"
    model.mkdir()
    (model / "model.tmdl").write_text(
        "model Model\ntable T\n\t/// {{bind:belopp}}\n\tcolumn belopp\n"
        "\t\tdisplayFolder: Belopp\n\t/// {{bind_display_folder:folder}}\n"
        "\tcolumn other\n\t\tdisplayFolder: Belopp\n"
    )
    dictionary = tmp_path / "dictionary.csv"
    dictionary.write_text("source,en-US\nbelopp,transaction\nfolder,Amounts\n")
    output = tmp_path / "out"
    result = run_cli("translate", str(model), str(output), "--dictionary", str(dictionary),
                     "--cultures", "en-US")
    assert result.returncode == 0, result.stderr
    text = (output / "cultures" / "en-US.tmdl").read_text()
    assert "caption: transaction" in text
    assert text.count("displayFolder:") == 1
    assert "displayFolder: Amounts" in text


def test_unbound_display_folder_skips_builtin_swedish_translation():
    obj = parse_text("table T\n\tdisplayFolder: Key Measures\n")[0]
    assert translate_object(obj, "sv-SE").display_folder is None
