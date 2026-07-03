import tempfile
import unittest
from pathlib import Path

from pbi_translator.scanner import find_tmdl_files

FIXTURES = Path(__file__).parent / "fixtures" / "model"


class ScannerTests(unittest.TestCase):
    def test_finds_model_tmdl(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            (tmp_path / "model.tmdl").touch()
            files = find_tmdl_files(tmp_path)
            self.assertTrue(any(path.name == "model.tmdl" for path in files))

    def test_finds_table_tmdl(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            (tmp_path / "tables").mkdir()
            (tmp_path / "tables" / "Sales.tmdl").touch()
            files = find_tmdl_files(tmp_path)
            self.assertTrue(any(path.name == "Sales.tmdl" for path in files))

    def test_skips_cultures_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            (tmp_path / "cultures").mkdir()
            (tmp_path / "cultures" / "sv-SE.tmdl").touch()
            (tmp_path / "model.tmdl").touch()
            files = find_tmdl_files(tmp_path)
            names = [path.name for path in files]
            self.assertNotIn("sv-SE.tmdl", names)
            self.assertIn("model.tmdl", names)

    def test_skips_nested_cultures_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            nested = tmp_path / "subfolder" / "cultures"
            nested.mkdir(parents=True)
            (nested / "en-US.tmdl").touch()
            (tmp_path / "model.tmdl").touch()
            files = find_tmdl_files(tmp_path)
            names = [path.name for path in files]
            self.assertNotIn("en-US.tmdl", names)

    def test_returns_sorted_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            (tmp_path / "tables").mkdir()
            for name in ("Zebra.tmdl", "Apple.tmdl", "model.tmdl"):
                target = tmp_path / name if name == "model.tmdl" else tmp_path / "tables" / name
                target.touch()
            files = find_tmdl_files(tmp_path)
            self.assertEqual(files, sorted(files))

    def test_fixture_model_finds_source_files(self) -> None:
        files = find_tmdl_files(FIXTURES)
        names = {path.name for path in files}
        self.assertIn("model.tmdl", names)
        self.assertIn("Sales.tmdl", names)
        self.assertIn("Customer.tmdl", names)

    def test_empty_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            self.assertEqual(find_tmdl_files(Path(tmp_dir)), [])


if __name__ == "__main__":
    unittest.main()
