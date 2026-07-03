"""Tests for the TMDL culture file emitter."""
from pathlib import Path

from pbi_translator.dictionary import GlobalDictionary
from pbi_translator.emitter import _encode_name, _encode_value, emit_culture
from pbi_translator.models import ModelInventory
from pbi_translator.parser import build_inventory
from pbi_translator.scanner import find_tmdl_files

FIXTURES = Path(__file__).parent / "fixtures" / "model"


# ---------------------------------------------------------------------------
# Encoding helpers
# ---------------------------------------------------------------------------

def test_encode_value_plain():
    assert _encode_value("Försäljning") == "Försäljning"


def test_encode_value_with_colon():
    assert _encode_value("Revenue: Total") == '"Revenue: Total"'


def test_encode_value_with_embedded_double_quote():
    assert _encode_value('Say "hi"') == '"Say ""hi"""'


def test_encode_name_plain():
    assert _encode_name("Sales") == "Sales"


def test_encode_name_with_space():
    assert _encode_name("Sales Amount") == "'Sales Amount'"


def test_encode_name_with_apostrophe():
    assert _encode_name("O'Brien") == "'O''Brien'"


# ---------------------------------------------------------------------------
# emit_culture output structure
# ---------------------------------------------------------------------------

def _fixture_inventory() -> ModelInventory:
    files = find_tmdl_files(FIXTURES)
    return build_inventory(files)


def test_emit_sv_se_starts_with_culture_line():
    inv = _fixture_inventory()
    text = emit_culture(inv, "sv-SE")
    assert text.startswith("culture sv-SE\n")


def test_emit_en_us_starts_with_culture_line():
    inv = _fixture_inventory()
    text = emit_culture(inv, "en-US")
    assert text.startswith("culture en-US\n")


def test_emit_has_translations_section():
    inv = _fixture_inventory()
    text = emit_culture(inv, "sv-SE")
    assert "\ttranslations\n" in text


def test_emit_sv_model_present():
    inv = _fixture_inventory()
    text = emit_culture(inv, "sv-SE")
    assert "model Model" in text


def test_emit_sv_sales_table_caption():
    inv = _fixture_inventory()
    text = emit_culture(inv, "sv-SE")
    assert "table Sales" in text
    assert 'caption: "Försäljning"' in text


def test_emit_sv_customer_table():
    inv = _fixture_inventory()
    text = emit_culture(inv, "sv-SE")
    assert "table Customer" in text
    assert 'caption: "Kund"' in text


def test_emit_sv_sales_amount_measure():
    inv = _fixture_inventory()
    text = emit_culture(inv, "sv-SE")
    assert "measure 'Sales Amount'" in text
    assert 'caption: "Försäljningsbelopp"' in text


def test_emit_sv_display_folder_key_measures():
    inv = _fixture_inventory()
    text = emit_culture(inv, "sv-SE")
    assert "displayFolder: Nyckeltal" in text


def test_emit_sv_column_order_date():
    inv = _fixture_inventory()
    text = emit_culture(inv, "sv-SE")
    assert "column 'Order Date'" in text
    assert 'caption: "Orderdatum"' in text


def test_emit_sv_column_display_folder():
    inv = _fixture_inventory()
    text = emit_culture(inv, "sv-SE")
    assert "displayFolder: Datumkolumner" in text


def test_emit_en_us_preserves_captions():
    inv = _fixture_inventory()
    text = emit_culture(inv, "en-US")
    assert 'caption: "Sales Amount"' in text
    assert 'caption: "Sales"' in text


def test_emit_en_us_preserves_display_folder():
    inv = _fixture_inventory()
    text = emit_culture(inv, "en-US")
    assert "displayFolder: Key Measures" in text


def test_emit_ends_with_newline():
    inv = _fixture_inventory()
    for culture in ("sv-SE", "en-US"):
        assert emit_culture(inv, culture).endswith("\n")


def test_emit_indentation_uses_tabs():
    inv = _fixture_inventory()
    text = emit_culture(inv, "sv-SE")
    assert "\ttranslations" in text


def test_emit_uses_doc_comment_bind_for_shared_caption(tmp_path):
    model = tmp_path / "model.tmdl"
    table_dir = tmp_path / "tables"
    table_dir.mkdir()
    table = table_dir / "bpa_results.tmdl"
    model.write_text("model Model\n", encoding="utf-8")
    table.write_text(
        "table bpa_results\n"
        "\t/// {{bind:workspace_caption}}\n"
        "\tcolumn workspace_id\n"
        "\t\tdataType: string\n"
        "\t\tsourceColumn: workspace\n",
        encoding="utf-8",
    )
    dictionary = GlobalDictionary()
    dictionary.add_translation("workspace_caption", "sv-SE", "Arbetsyta")

    text = emit_culture(build_inventory([model, table]), "sv-SE", dictionary)

    assert "column workspace_id" in text
    assert 'caption: "Arbetsyta"' in text
    assert "{{bind:" not in text


def test_emit_can_preserve_unmapped_technical_caption(tmp_path):
    model = tmp_path / "model.tmdl"
    table_dir = tmp_path / "tables"
    table_dir.mkdir()
    table = table_dir / "bpa_results.tmdl"
    model.write_text("model Model\n", encoding="utf-8")
    table.write_text(
        "table bpa_results\n"
        "\tcolumn workspace_id\n",
        encoding="utf-8",
    )

    text = emit_culture(
        build_inventory([model, table]),
        "en-US",
        preserve_technical_names=True,
    )

    assert "column workspace_id" in text
    assert 'caption: "workspace_id"' in text


# ---------------------------------------------------------------------------
# write_culture_files
# ---------------------------------------------------------------------------

def test_write_culture_files(tmp_path):
    from pbi_translator.emitter import write_culture_files
    inv = _fixture_inventory()
    written = write_culture_files(inv, tmp_path, ["sv-SE", "en-US"])

    assert "sv-SE" in written
    assert "en-US" in written

    sv_path = tmp_path / "cultures" / "sv-SE.tmdl"
    en_path = tmp_path / "cultures" / "en-US.tmdl"
    assert sv_path.exists()
    assert en_path.exists()

    sv_text = sv_path.read_text(encoding="utf-8")
    assert sv_text.startswith("culture sv-SE")

    en_text = en_path.read_text(encoding="utf-8")
    assert en_text.startswith("culture en-US")


def test_write_creates_output_subdirectory(tmp_path):
    from pbi_translator.emitter import write_culture_files
    inv = _fixture_inventory()
    out = tmp_path / "new_output"
    write_culture_files(inv, out, ["sv-SE"])
    assert (out / "cultures" / "sv-SE.tmdl").exists()
