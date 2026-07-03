"""Tests for the translation engine."""

from pbi_translator.dictionary import GlobalDictionary
from pbi_translator.models import TranslatableObject
from pbi_translator.translator import (
    SUPPORTED_CULTURES,
    _sv_translate,
    humanize,
    translate_object,
)

# ---------------------------------------------------------------------------
# humanize
# ---------------------------------------------------------------------------

def test_humanize_camel_case():
    assert humanize("SalesAmount") == "Sales Amount"


def test_humanize_snake_case():
    assert humanize("sales_amount") == "Sales Amount"


def test_humanize_already_spaced():
    assert humanize("Sales Amount") == "Sales Amount"


def test_humanize_all_upper():
    assert humanize("SALES") == "Sales"


def test_humanize_mixed():
    result = humanize("totalCostYTD")
    assert result[0].isupper()
    assert "Cost" in result or "cost" in result.lower()


# ---------------------------------------------------------------------------
# Swedish phrase dictionary
# ---------------------------------------------------------------------------

def test_sv_exact_phrase_sales_amount():
    assert _sv_translate("Sales Amount") == "F\u00f6rs\u00e4ljningsbelopp"


def test_sv_exact_phrase_case_insensitive():
    assert _sv_translate("SALES AMOUNT") == "F\u00f6rs\u00e4ljningsbelopp"


def test_sv_exact_phrase_key_measures():
    assert _sv_translate("Key Measures") == "Nyckeltal"


def test_sv_exact_phrase_total_cost():
    assert _sv_translate("Total Cost") == "Total kostnad"


def test_sv_token_fallback():
    result = _sv_translate("Total Revenue")
    assert "Int\u00e4kter" in result or "Int" in result


def test_sv_unknown_term_returns_source():
    result = _sv_translate("Xyzzy")
    assert result == "Xyzzy"


def test_sv_empty_string():
    assert _sv_translate("") == ""


# ---------------------------------------------------------------------------
# translate_object
# ---------------------------------------------------------------------------

def _make_obj(**kwargs) -> TranslatableObject:
    defaults = dict(kind="measure", name="Sales Amount", parent="Sales")
    defaults.update(kwargs)
    return TranslatableObject(**defaults)


def test_translate_object_en_us_preserves_caption():
    obj = _make_obj(source_caption="Sales Amount", source_display_folder="Key Measures")
    props = translate_object(obj, "en-US")
    assert props.caption == "Sales Amount"
    assert props.display_folder == "Key Measures"


def test_translate_object_en_us_humanizes_when_no_caption():
    obj = _make_obj(name="TotalCostYTD", source_caption=None)
    props = translate_object(obj, "en-US")
    assert props.caption[0].isupper()
    assert "Cost" in props.caption


def test_translate_object_can_preserve_technical_name_when_no_caption():
    obj = _make_obj(name="workspace_id", source_caption=None)
    props = translate_object(obj, "en-US", preserve_technical_names=True)
    assert props.caption == "workspace_id"


def test_translate_object_sv_se_known_phrase():
    obj = _make_obj(source_caption="Sales Amount")
    props = translate_object(obj, "sv-SE")
    assert props.caption == "F\u00f6rs\u00e4ljningsbelopp"


def test_translate_object_sv_se_display_folder():
    obj = _make_obj(source_caption="X", source_display_folder="Key Measures")
    props = translate_object(obj, "sv-SE")
    assert props.display_folder == "Nyckeltal"


def test_translate_object_sv_se_description_translated():
    obj = _make_obj(source_caption="X", source_description="Total sales amount")
    props = translate_object(obj, "sv-SE")
    assert props.description is not None
    assert "f\u00f6rs\u00e4ljning" in props.description.lower()


def test_translate_object_sv_se_fallback_when_unknown():
    obj = _make_obj(source_caption="Xyzzy Foo")
    props = translate_object(obj, "sv-SE")
    assert props.caption == "Xyzzy Foo"


def test_translate_object_sv_se_table():
    obj = TranslatableObject(kind="table", name="Sales", source_caption="Sales")
    props = translate_object(obj, "sv-SE")
    assert props.caption == "F\u00f6rs\u00e4ljning"


def test_translate_object_sv_se_customer_table():
    obj = TranslatableObject(kind="table", name="Customer", source_caption="Customer")
    props = translate_object(obj, "sv-SE")
    assert props.caption == "Kund"


def test_translate_object_uses_global_dictionary_before_builtin_rules():
    obj = _make_obj(source_caption="Sales Amount")
    dictionary = GlobalDictionary(entries={"sales amount": {"sv-SE": "Omsättning special"}})
    props = translate_object(obj, "sv-SE", dictionary=dictionary)
    assert props.caption == "Omsättning special"


def test_translate_object_uses_global_dictionary_for_en_us_override():
    obj = _make_obj(source_caption="Sales Amount")
    dictionary = GlobalDictionary(entries={"sales amount": {"en-US": "Revenue"}})
    props = translate_object(obj, "en-US", dictionary=dictionary)
    assert props.caption == "Revenue"


def test_translate_object_uses_bind_key_for_dictionary_caption():
    obj = _make_obj(
        name="workspace_id",
        source_caption=None,
        translation_bindings={"caption": "workspace_caption"},
    )
    dictionary = GlobalDictionary()
    dictionary.add_translation("workspace_caption", "sv-SE", "Arbetsyta")

    props = translate_object(obj, "sv-SE", dictionary=dictionary)

    assert props.caption == "Arbetsyta"
    assert props.sources["caption"] == "external"


def test_arbitrary_culture_preserves_source():
    obj = _make_obj()
    assert translate_object(obj, "fr-FR").caption == "Sales Amount"


def test_supported_cultures_constant():
    assert "sv-SE" in SUPPORTED_CULTURES
    assert "en-US" in SUPPORTED_CULTURES
