"""Regression coverage for upstream ignoring case-only column and table captions."""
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
from pbi_translator.tmdl import decode_value, encode_property, encode_value


@pytest.mark.parametrize(
    "name,caption",
    [("customer", "Customer"), ("CUSTOMER", "customer"), ("Customer", "cUsToMeR"),
     ("ålder", "Ålder"), ('customer "name"', 'Customer "Name"')],
)
@pytest.mark.parametrize("replace", [False, True])
def test_case_only_column_caption_is_fixed_in_fresh_and_existing_output(
    tmp_path, name, caption, replace,
):
    """Fix both new translations and old unpadded captions retained by merges."""
    inventory = ModelInventory(
        model_obj=TranslatableObject(kind="model", name="M"),
        tables=[TranslatableObject(kind="table", name="T")],
        columns=[TranslatableObject(kind="column", name=name, parent="T",
                                    translation_bindings={"caption": "key"})],
    )
    dictionary = GlobalDictionary()
    dictionary.add_translation("key", "en-US", caption)
    fresh = emit_culture(inventory, "en-US", dictionary)
    expected = "\t" * 5 + "caption: " + encode_value(caption + " ")
    assert expected in fresh.splitlines()
    assert dictionary.lookup("key", "en-US") == caption
    output = tmp_path / "out"
    (output / "cultures").mkdir(parents=True)
    culture = output / "cultures" / "en-US.tmdl"
    culture.write_text(fresh.replace(encode_value(caption + " "), encode_value(caption)))
    for _ in range(2):
        plan = build_generation_plan(inventory, output, ["en-US"], dictionary=dictionary,
                                     replace_existing=replace)
        content = plan.files[0].content
        assert expected in content.splitlines()
        culture.write_text(content)
    assert decode_value(expected.split(": ", 1)[1]) == caption + " "


@pytest.mark.parametrize("kind", ["model", "measure", "hierarchy", "level"])
def test_case_only_fix_excludes_other_object_kinds(kind):
    """The workaround addresses columns and tables only."""
    assert encode_property(kind, "customer", "caption", "Customer") == "Customer"


@pytest.mark.parametrize("kind", ["column", "table"])
def test_case_only_fix_applies_to_columns_and_tables(kind):
    """The workaround pads case-only captions for columns and tables."""
    assert encode_property(kind, "customer", "caption", "Customer") == '"Customer "'


@pytest.mark.parametrize("property_name", ["description", "displayFolder"])
def test_case_only_fix_excludes_other_properties(property_name):
    """Descriptions and display folders are not affected by the upstream issue."""
    assert encode_property("column", "customer", property_name, "Customer") == "Customer"


@pytest.mark.parametrize("caption", ["customer", "Client", "Customer ", " Customer", ""])
def test_case_only_fix_leaves_other_caption_values_unchanged(caption):
    """Exact names, unrelated translations, and existing padding stay unchanged."""
    assert encode_property("column", "customer", "caption", caption) == encode_value(caption)


@pytest.mark.parametrize("replace", [False, True])
def test_cli_case_only_column_caption_rerun_is_byte_identical(tmp_path, replace):
    """The actual CLI writes one space and remains stable across repeated runs."""
    model = tmp_path / "model"
    model.mkdir()
    (model / "model.tmdl").write_text("model M\ntable T\n\tcolumn customer\n")
    dictionary = tmp_path / "dictionary.csv"
    dictionary.write_text("source,en-US\ncustomer,Customer\n")
    output = tmp_path / "out"
    command = [sys.executable, "-m", "pbi_translator", "translate", str(model), str(output),
               "--dictionary", str(dictionary), "--cultures", "en-US"]
    if replace:
        command.append("--replace-existing")
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))

    def run(*extra):
        """Invoke the CLI and surface its diagnostics on failure."""
        result = subprocess.run(  # noqa: S603
            [*command, *extra], env=env, text=True, capture_output=True, check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        return result

    run()
    culture = output / "cultures" / "en-US.tmdl"
    initial = culture.read_bytes()
    assert b'caption: "Customer "' in initial
    diff = run("--dry-run", "--diff")
    assert "--- " not in diff.stdout
    assert "+++ " not in diff.stdout
    run()
    assert culture.read_bytes() == initial
