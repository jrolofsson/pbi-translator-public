"""Opt-in live Fabric dictionary smoke test; credentials never enter argv."""
from __future__ import annotations

import os
import sys

from pbi_translator.fabric_dictionary import FabricDictionaryConfig, load_fabric_dictionary


def required(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"Missing required environment variable {name}.")
    return value


def main() -> int:
    config = FabricDictionaryConfig(
        server=required("PBI_TRANSLATOR_FABRIC_SERVER"),
        database=required("PBI_TRANSLATOR_FABRIC_DATABASE"),
        table=required("PBI_TRANSLATOR_FABRIC_TABLE"),
        authentication=os.environ.get(
            "PBI_TRANSLATOR_FABRIC_AUTHENTICATION", "ActiveDirectoryMsi"
        ),
    )
    dictionary = load_fabric_dictionary(config, ["sv-SE", "en-US", "fr-FR"])
    print(f"Fabric smoke loaded {sum(len(row) for row in dictionary.entries.values())} entries.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
