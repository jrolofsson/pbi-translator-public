"""
Deterministic translation engine for TMDL model objects.

Built-in translation is available for Swedish. Other cultures preserve source
text unless an external dictionary supplies a translation.
  * ``sv-SE``  – Swedish; phrase-dictionary first, token-by-token fallback.
  * ``en-US``  – English; preserve source text; humanise names that lack a
                 source caption.

@decision DEC-STRICT-002
@title Require dictionary values for all explicit bindings
@status accepted
@rationale Source fallbacks and preserved output must never mask missing bound values.

@decision DEC-TRANS-001
@title    Phrase-dictionary with token-fallback strategy for sv-SE
@status   accepted
@rationale  A curated phrase dictionary covers the most common PBI field names
            with high fidelity. When a phrase is not in the dictionary each
            space-separated token is looked up individually. Falling back to the
            source text ensures the emitter always has a value to emit.

@decision DEC-TRANS-002
@title    en-US preserves source text; humanises only when no caption exists
@status   accepted
@rationale  English is typically the source language, so source captions are
            already correct English. Humanisation is applied only when a field
            has no caption.
"""
from __future__ import annotations

import re
from typing import Dict, Optional

from .dictionary import GlobalDictionary
from .models import TranslatableObject, TranslatedProperties

SUPPORTED_CULTURES = ("sv-SE", "en-US")
_SV_PHRASES: Dict[str, str] = {
    'sales amount': 'Försäljningsbelopp',
    'total sales': 'Total försäljning',
    'net sales': 'Nettoomsättning',
    'gross sales': 'Bruttoomsättning',
    'sales quantity': 'Försäljningsvolym',
    'revenue': 'Intäkter',
    'net revenue': 'Nettointäkter',
    'gross revenue': 'Bruttointäkter',
    'profit': 'Vinst',
    'gross profit': 'Bruttovinst',
    'net profit': 'Nettovinst',
    'profit margin': 'Vinstmarginal',
    'cost': 'Kostnad',
    'total cost': 'Total kostnad',
    'unit cost': 'Enhetskostnad',
    'budget': 'Budget',
    'forecast': 'Prognos',
    'actual': 'Utfall',
    'variance': 'Avvikelse',
    'quantity': 'Antal',
    'volume': 'Volym',
    'amount': 'Belopp',
    'price': 'Pris',
    'unit price': 'Enhetspris',
    'discount': 'Rabatt',
    'tax': 'Moms',
    'total': 'Totalt',
    'sales': 'Försäljning',
    'customer': 'Kund',
    'customers': 'Kunder',
    'product': 'Produkt',
    'products': 'Produkter',
    'date': 'Datum',
    'order': 'Order',
    'orders': 'Order',
    'invoice': 'Faktura',
    'invoices': 'Fakturor',
    'employee': 'Anställd',
    'employees': 'Anställda',
    'region': 'Region',
    'country': 'Land',
    'category': 'Kategori',
    'subcategory': 'Underkategori',
    'department': 'Avdelning',
    'store': 'Butik',
    'channel': 'Kanal',
    'segment': 'Segment',
    'account': 'Konto',
    'accounts': 'Konton',
    'currency': 'Valuta',
    'order date': 'Orderdatum',
    'ship date': 'Leveransdatum',
    'due date': 'Förfallodatum',
    'customer name': 'Kundnamn',
    'customer id': 'Kund-ID',
    'product name': 'Produktnamn',
    'product id': 'Produkt-ID',
    'order id': 'Order-ID',
    'invoice number': 'Fakturanummer',
    'year': 'År',
    'month': 'Månad',
    'quarter': 'Kvartal',
    'week': 'Vecka',
    'day': 'Dag',
    'name': 'Namn',
    'description': 'Beskrivning',
    'status': 'Status',
    'type': 'Typ',
    'code': 'Kod',
    'number': 'Nummer',
    'id': 'ID',
    'key measures': 'Nyckeltal',
    'key metrics': 'Nyckeltal',
    'measures': 'Mått',
    'kpis': 'Nyckeltal',
    'date columns': 'Datumkolumner',
    'demographics': 'Demografi',
    'financials': 'Ekonomi',
    'finance': 'Ekonomi',
    'logistics': 'Logistik',
    'geography': 'Geografi',
    'model': 'Modell',
    'date hierarchy': 'Datumhierarki',
    'calendar': 'Kalender',
    'fiscal year': 'Räkenskapsår',
    'fiscal': 'Räkenskapsår',
    'total sales amount': 'Totalt försäljningsbelopp',
    'sales model': 'Försäljningsmodell',
}

_SV_TOKENS: Dict[str, str] = {
    'sales': 'Försäljning',
    'revenue': 'Intäkter',
    'profit': 'Vinst',
    'cost': 'Kostnad',
    'total': 'Total',
    'net': 'Netto',
    'gross': 'Brutto',
    'quantity': 'Antal',
    'amount': 'Belopp',
    'price': 'Pris',
    'average': 'Genomsnitt',
    'avg': 'Genomsnitt',
    'count': 'Antal',
    'sum': 'Summa',
    'min': 'Min',
    'max': 'Max',
    'ytd': 'ÅTD',
    'mtd': 'MTD',
    'qtd': 'KTD',
    'year': 'År',
    'month': 'Månad',
    'quarter': 'Kvartal',
    'week': 'Vecka',
    'day': 'Dag',
    'date': 'Datum',
    'budget': 'Budget',
    'forecast': 'Prognos',
    'actual': 'Utfall',
    'variance': 'Avvikelse',
    'customer': 'Kund',
    'product': 'Produkt',
    'order': 'Order',
    'invoice': 'Faktura',
    'employee': 'Anställd',
    'region': 'Region',
    'country': 'Land',
    'store': 'Butik',
    'department': 'Avdelning',
    'category': 'Kategori',
    'name': 'Namn',
    'id': 'ID',
    'number': 'Nummer',
    'status': 'Status',
    'type': 'Typ',
    'description': 'Beskrivning',
    'measure': 'Mått',
    'measures': 'Mått',
    'metrics': 'Mätvärden',
    'hierarchy': 'Hierarki',
    'discount': 'Rabatt',
    'tax': 'Moms',
}

def humanize(name: str) -> str:
    """Convert raw identifier to human-readable label (CamelCase/snake_case)."""
    name = name.replace("_", " ").replace("-", " ")
    name = re.sub(r"([a-z\d])([A-Z])", r"\1 \2", name)
    name = re.sub(r"\s+", " ", name).strip()
    if name == name.lower() or name == name.upper():
        return name.title()
    # Ensure first character is capitalised
    return name[0].upper() + name[1:] if name else name


def _sv_translate(text: str) -> str:
    """Translate *text* to Swedish via phrase dict then token fallback."""
    if not text:
        return text
    key = text.strip().lower()
    if key in _SV_PHRASES:
        return _SV_PHRASES[key]
    tokens = key.split()
    translated = [_SV_TOKENS.get(t, t) for t in tokens]
    if translated:
        translated[0] = translated[0].capitalize()
    if any(t.lower() in _SV_TOKENS for t in tokens):
        return " ".join(translated)
    return text


def _dictionary_lookup(
    dictionary: Optional[GlobalDictionary],
    source_text: Optional[str],
    culture: str,
    property_name: str = "caption",
) -> Optional[str]:
    if dictionary is None:
        return None
    if property_name == "description":
        return dictionary.lookup_description(source_text, culture)
    return dictionary.lookup(source_text, culture)


def _translate_text(
    source_text: Optional[str],
    *,
    culture: str,
    dictionary: Optional[GlobalDictionary] = None,
    dictionary_only: bool = False,
    dictionary_source_text: Optional[str] = None,
    property_name: str = "caption",
) -> tuple[Optional[str], str]:
    override = _dictionary_lookup(
        dictionary, dictionary_source_text or source_text, culture, property_name
    )
    if override is not None:
        return override, "external"
    if dictionary_only:
        return None, "missing"
    if source_text is None:
        return None, "missing"
    if culture != "sv-SE":
        return source_text, "source_preserved"
    translated = _sv_translate(source_text)
    return translated, "built_in" if translated != source_text else "fallback"


def translate_object(
    obj: TranslatableObject,
    culture: str,
    dictionary: Optional[GlobalDictionary] = None,
    dictionary_only: bool = False,
    preserve_technical_names: bool = False,
) -> TranslatedProperties:
    """Return translated properties for *obj* in *culture*."""
    for property_name, key in obj.translation_bindings.items():
        namespace = dictionary
        if dictionary is not None and property_name == "description":
            namespace = dictionary.descriptions or dictionary
        value = namespace.lookup_exact(key, culture) if namespace is not None else None
        if value is None or not value.strip():
            raise ValueError(
                f"{obj.source_file}:{obj.source_line}: unresolved binding for "
                f"{obj.kind} {obj.path!r}, property {property_name!r}, "
                f"key {key!r}, culture {culture!r}: dictionary value is missing or blank."
            )
    source_caption = obj.source_caption or (
        obj.name if preserve_technical_names else humanize(obj.name)
    )
    dictionary_caption_source = (
        obj.translation_bindings.get("caption") or obj.source_caption or obj.name
    )
    caption, caption_source = _translate_text(
            source_caption,
            culture=culture,
            dictionary=dictionary,
            dictionary_only=dictionary_only,
            dictionary_source_text=dictionary_caption_source,
        )
    description, description_source = _translate_text(
            obj.source_description,
            culture=culture,
            dictionary=dictionary,
            dictionary_only=dictionary_only,
            dictionary_source_text=obj.translation_bindings.get("description"),
            property_name="description",
        )
    display_folder, display_folder_source = (None, "not_requested")
    if "displayFolder" in obj.translation_bindings:
        display_folder, display_folder_source = _translate_text(
            obj.source_display_folder,
            culture=culture,
            dictionary=dictionary,
            dictionary_only=dictionary_only,
            dictionary_source_text=obj.translation_bindings.get("displayFolder"),
        )
    return TranslatedProperties(
        caption=caption,
        description=description,
        display_folder=display_folder,
        sources={
            "caption": caption_source,
            "description": description_source,
            "displayFolder": display_folder_source,
        },
    )
