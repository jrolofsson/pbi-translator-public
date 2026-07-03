import unittest
from pathlib import Path

from pbi_translator.parser import TmdlInputError, build_inventory, parse_file, parse_text
from pbi_translator.scanner import find_tmdl_files

FIXTURE_ROOT = Path(__file__).parent / "fixtures" / "model"


class ParserTests(unittest.TestCase):
    def test_parse_sales_file_extracts_objects_and_properties(self) -> None:
        sales_file = FIXTURE_ROOT / "tables" / "Sales.tmdl"
        objects = parse_file(sales_file)

        self.assertEqual(
            [item.kind for item in objects],
            [
                "column",
                "column",
                "column",
                "measure",
                "measure",
                "hierarchy",
                "table",
            ],
        )
        sales_amount = next(
            item
            for item in objects
            if item.kind == "measure" and item.name == "Sales Amount"
        )
        self.assertEqual(sales_amount.parent, "Sales")
        self.assertEqual(sales_amount.source_display_folder, "Key Measures")
        self.assertEqual(sales_amount.source_description, "Total sales amount")

    def test_build_inventory_aggregates_multiple_files(self) -> None:
        inventory = build_inventory(find_tmdl_files(FIXTURE_ROOT))
        self.assertEqual(inventory.model_obj.name, "Model")
        self.assertEqual([table.name for table in inventory.tables], ["Customer", "Sales"])
        self.assertEqual(len(inventory.columns), 6)
        self.assertEqual(len(inventory.measures), 2)
        self.assertEqual(len(inventory.hierarchies), 1)

    def test_doc_comment_bind_attaches_caption_key_to_next_object(self) -> None:
        objects = parse_text(
            "table bpa_results\n"
            "\t/// {{bind:workspace_caption}}\n"
            "\tcolumn workspace_id\n"
            "\t\tdataType: string\n"
        )

        workspace = next(item for item in objects if item.name == "workspace_id")
        self.assertEqual(
            workspace.translation_bindings,
            {"caption": "workspace_caption"},
        )
        self.assertIsNone(workspace.source_description)

    def test_doc_comment_bind_does_not_cross_blank_line(self) -> None:
        objects = parse_text(
            "table bpa_results\n"
            "\t/// {{bind:workspace_caption}}\n"
            "\n"
            "\tcolumn workspace_id\n"
        )

        workspace = next(item for item in objects if item.name == "workspace_id")
        self.assertEqual(workspace.translation_bindings, {})

    def test_mixed_indent_doc_comment_bind_is_allowed(self) -> None:
        objects = parse_text(
            "table bpa_results\n"
            "\t /// {{bind:workspace_caption}}\n"
            "\tcolumn workspace_id\n"
        )

        workspace = next(item for item in objects if item.name == "workspace_id")
        self.assertEqual(workspace.translation_bindings["caption"], "workspace_caption")

    def test_mixed_indent_supported_object_still_fails(self) -> None:
        with self.assertRaisesRegex(TmdlInputError, "<memory>:2: Mixed tabs and spaces"):
            parse_text(
                "table bpa_results\n"
                "\t column workspace_id\n"
            )

    def test_mixed_indent_unsupported_expression_line_is_ignored(self) -> None:
        objects = parse_text(
            "expression DirectLake =\n"
            "\t\t    Source = AzureStorage.DataLake(\"https://example.invalid\")\n"
            "\t\t    Source\n"
            "model Model\n"
        )

        self.assertEqual([item.kind for item in objects], ["model"])

    def test_description_bind_marker_is_metadata_not_description_text(self) -> None:
        objects = parse_text(
            "table bpa_results\n"
            "\tcolumn workspace_id\n"
            "\t\tdescription: \"{{bind:workspace_caption}}\"\n"
        )

        workspace = next(item for item in objects if item.name == "workspace_id")
        self.assertEqual(workspace.translation_bindings["caption"], "workspace_caption")
        self.assertIsNone(workspace.source_description)


if __name__ == "__main__":
    unittest.main()
