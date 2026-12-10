"""Production-oriented command line interface."""
from __future__ import annotations

import argparse
import os
import stat
import sys
from pathlib import Path

from .dictionary import load_global_dictionary
from .fabric_dictionary import FabricDictionaryConfig, SecretValue, load_fabric_dictionary
from .limits import Limits
from .locale import canonicalize_culture, canonicalize_cultures
from .parser import TmdlInputError, build_inventory
from .pipeline import (
    OutputSafetyError,
    add_text_artifact,
    build_generation_plan,
    commit_generation_plan,
    coverage_json,
)
from .scanner import find_tmdl_files
from .translator import SUPPORTED_CULTURES

EXIT_USAGE = 2
EXIT_INPUT = 3
EXIT_COVERAGE = 4
EXIT_PROVIDER = 5
EXIT_VALIDATION = 6
EXIT_OUTPUT = 7


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pbi-translator")
    sub = parser.add_subparsers(dest="command")
    tr = sub.add_parser("translate", help="Generate validated TMDL culture files.")
    tr.add_argument("input_dir", type=Path)
    tr.add_argument("output_dir", type=Path, nargs="?")
    tr.add_argument("--output", dest="output_dir_flag", type=Path)
    tr.add_argument("--cultures", nargs="+", default=list(SUPPORTED_CULTURES))
    tr.add_argument("--dictionary", dest="dictionary_path", type=Path)
    tr.add_argument("--dictionary-only", action="store_true")
    tr.add_argument(
        "--preserve-technical-names",
        action="store_true",
        help="Use raw object names as fallback captions when no dictionary or bind mapping exists.",
    )
    tr.add_argument("--dictionary-normalize-separators", action="store_true")
    tr.add_argument("--dictionary-prefix-replace", action="store_true")
    tr.add_argument("--fabric-server")
    tr.add_argument("--fabric-database")
    tr.add_argument("--fabric-table")
    tr.add_argument("--fabric-driver", default="ODBC Driver 18 for SQL Server")
    tr.add_argument("--fabric-authentication")
    tr.add_argument("--fabric-client-id")
    tr.add_argument("--fabric-client-secret-env", default="PBI_TRANSLATOR_FABRIC_CLIENT_SECRET")
    tr.add_argument("--fabric-connection-string-env")
    tr.add_argument("--fabric-connection-string-file", type=Path)
    tr.add_argument("--fabric-timeout", type=int, default=30)
    tr.add_argument("--fabric-source-column", default="source_text")
    tr.add_argument("--fabric-culture-column", default="target_culture")
    tr.add_argument("--fabric-translation-column", default="translated_text")
    tr.add_argument("--fabric-culture-columns", nargs="+")
    tr.add_argument(
        "--fabric-description-columns", nargs="+",
        help="Description CULTURE=COLUMN mappings, separate from captions.",
    )
    tr.add_argument("--fabric-active-column")
    tr.add_argument("--fabric-client-secret", help=argparse.SUPPRESS)
    tr.add_argument("--fabric-connection-string", help=argparse.SUPPRESS)
    tr.add_argument("--dry-run", action="store_true")
    tr.add_argument("--diff", action="store_true")
    tr.add_argument("--replace-existing", action="store_true")
    tr.add_argument("--force-replace-file", action="store_true")
    tr.add_argument("--coverage-json", type=Path)
    tr.add_argument("--min-coverage", type=float, default=0.0)
    tr.add_argument("--fail-on-missing", action="store_true")
    tr.add_argument("--strict", action="store_true")
    tr.add_argument("--max-tmdl-files", type=int, default=Limits.max_tmdl_files)
    tr.add_argument("--max-tmdl-file-bytes", type=int, default=Limits.max_tmdl_file_bytes)
    tr.add_argument("--max-tmdl-total-bytes", type=int, default=Limits.max_tmdl_total_bytes)
    tr.add_argument("--max-csv-bytes", type=int, default=Limits.max_csv_bytes)
    tr.add_argument("--max-csv-rows", type=int, default=Limits.max_csv_rows)
    tr.add_argument("--max-fabric-rows", type=int, default=Limits.max_fabric_rows)
    tr.add_argument("--fabric-batch-size", type=int, default=Limits.fabric_batch_size)
    tr.add_argument("--max-generated-bytes", type=int, default=Limits.max_generated_bytes)
    tr.add_argument("--max-cultures", type=int, default=Limits.max_cultures)
    tr.add_argument("-v", "--verbose", action="store_true")
    return parser


def _parse_cultures(values: list[str]) -> list[str]:
    return [part.strip() for value in values for part in value.split(",") if part.strip()]


def _culture_columns(values: list[str] | None) -> dict[str, str] | None:
    if not values:
        return None
    result: dict[str, str] = {}
    for value in values:
        for item in value.split(","):
            if "=" not in item:
                raise ValueError("Fabric culture columns must use CULTURE=COLUMN.")
            culture_raw, column = (part.strip() for part in item.split("=", 1))
            culture = canonicalize_culture(culture_raw) if culture_raw else ""
            if not culture or not column or culture in result:
                raise ValueError("Fabric culture column mappings must be unique and non-empty.")
            result[culture] = column
    return result


def _resolve_output_dir(output_dir: Path) -> Path:
    definition = output_dir / "definition"
    if (
        output_dir.name.endswith(".SemanticModel")
        and (output_dir / "definition.pbism").is_file()
        and (definition / "model.tmdl").is_file()
    ):
        return definition
    return output_dir


def _read_secret_file(path: Path) -> SecretValue:
    if path.is_symlink() or not path.is_file():
        raise ValueError("Fabric connection-string file must be a regular, non-symlink file.")
    if os.name == "posix" and stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise ValueError(
            "Fabric connection-string file permissions must not allow group/other access."
        )
    value = path.read_text(encoding="utf-8").strip()
    if not value:
        raise ValueError("Fabric connection-string file is empty.")
    return SecretValue(value)


def _secret_env(name: str | None) -> SecretValue | None:
    if not name:
        return None
    value = os.environ.get(name)
    return SecretValue(value) if value else None


def _fabric_requested(args: argparse.Namespace) -> bool:
    return any((
        args.fabric_server, args.fabric_database, args.fabric_table,
        args.fabric_connection_string_env, args.fabric_connection_string_file,
    ))


def _limits(args: argparse.Namespace) -> Limits:
    values = Limits(
        max_tmdl_files=args.max_tmdl_files,
        max_tmdl_file_bytes=args.max_tmdl_file_bytes,
        max_tmdl_total_bytes=args.max_tmdl_total_bytes,
        max_csv_bytes=args.max_csv_bytes,
        max_csv_rows=args.max_csv_rows,
        max_fabric_rows=args.max_fabric_rows,
        fabric_batch_size=args.fabric_batch_size,
        max_generated_bytes=args.max_generated_bytes,
        max_cultures=args.max_cultures,
    )
    values.validate()
    return values


def _load_dictionary(args, cultures: list[str], limits: Limits):
    using_csv = args.dictionary_path is not None
    using_fabric = _fabric_requested(args)
    if using_csv and using_fabric:
        raise ValueError("Choose either CSV or Fabric dictionary input.")
    if args.dictionary_only and not (using_csv or using_fabric):
        raise ValueError("--dictionary-only requires a dictionary source.")
    if using_csv:
        if not args.dictionary_path.is_file():
            raise ValueError(f"Dictionary CSV does not exist: {args.dictionary_path}")
        return load_global_dictionary(
            args.dictionary_path,
            normalize_separators=args.dictionary_normalize_separators,
            prefix_replace=args.dictionary_prefix_replace,
            limits=limits,
        )
    if not using_fabric:
        return None
    if not args.fabric_table:
        raise ValueError("Fabric dictionary requires --fabric-table.")
    connection = None
    if args.fabric_connection_string_env:
        connection = _secret_env(args.fabric_connection_string_env)
        if connection is None:
            raise ValueError(
                f"Environment variable {args.fabric_connection_string_env!r} is not set."
            )
    if args.fabric_connection_string_file:
        if connection:
            raise ValueError("Choose one Fabric connection-string source.")
        connection = _read_secret_file(args.fabric_connection_string_file)
    secret = _secret_env(args.fabric_client_secret_env)
    if (
        args.fabric_client_id
        and not secret
        and args.fabric_authentication == "ActiveDirectoryServicePrincipal"
    ):
        raise ValueError(
            f"Set {args.fabric_client_secret_env!r} or use passwordless authentication."
        )
    return load_fabric_dictionary(FabricDictionaryConfig(
        table=args.fabric_table, connection_string=connection,
        server=args.fabric_server, database=args.fabric_database,
        driver=args.fabric_driver, authentication=args.fabric_authentication,
        client_id=args.fabric_client_id, client_secret=secret,
        timeout=args.fabric_timeout, source_column=args.fabric_source_column,
        culture_column=args.fabric_culture_column,
        translation_column=args.fabric_translation_column,
        culture_columns=_culture_columns(args.fabric_culture_columns),
        description_columns=_culture_columns(args.fabric_description_columns),
        active_column=args.fabric_active_column,
        normalize_separators=args.dictionary_normalize_separators,
        prefix_replace=args.dictionary_prefix_replace, limits=limits,
    ), cultures)


def _error(code: int, message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return code


def main(argv=None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else EXIT_USAGE
    if args.command is None:
        parser.print_help()
        return 1
    if args.fabric_client_secret is not None:
        return _error(
            EXIT_USAGE, "--fabric-client-secret is insecure and no longer supported; "
            "use --fabric-client-secret-env NAME."
        )
    if args.fabric_connection_string is not None:
        return _error(
            EXIT_USAGE, "--fabric-connection-string is insecure and no longer supported; "
            "use --fabric-connection-string-env NAME or --fabric-connection-string-file PATH."
        )
    output_dir = args.output_dir_flag or args.output_dir
    if output_dir is None:
        return _error(EXIT_USAGE, "OUTPUT_DIR or --output is required.")
    output_dir = _resolve_output_dir(output_dir)
    if not args.input_dir.is_dir():
        return _error(EXIT_INPUT, f"INPUT_DIR is not a directory: {args.input_dir}")
    try:
        limits = _limits(args)
        cultures = canonicalize_cultures(_parse_cultures(args.cultures), limits.max_cultures)
        if not 0 <= args.min_coverage <= 100:
            raise ValueError("--min-coverage must be between 0 and 100.")
        files = find_tmdl_files(args.input_dir, limits)
        if not files:
            return _error(EXIT_INPUT, f"No .tmdl files found under {args.input_dir}.")
        if args.verbose:
            print(f"Found {len(files)} TMDL source file(s).")
        inventory = build_inventory(files, limits)
        if inventory.model_obj is None:
            return _error(EXIT_INPUT, "No model declaration was found.")
        if not inventory.tables:
            return _error(EXIT_INPUT, "No table declarations were found.")
        if len(inventory.all_objects()) <= 2:
            return _error(EXIT_INPUT, "No usable translatable model objects were found.")
    except UnicodeDecodeError as exc:
        return _error(EXIT_INPUT, f"TMDL source file is not valid UTF-8: {exc.reason}")
    except (ValueError, TmdlInputError, OSError) as exc:
        return _error(EXIT_INPUT, str(exc))
    try:
        dictionary = _load_dictionary(args, cultures, limits)
    except RuntimeError as exc:
        return _error(EXIT_PROVIDER, str(exc))
    except (ValueError, OSError) as exc:
        return _error(EXIT_INPUT, str(exc))
    if dictionary and dictionary.warnings:
        for warning in dictionary.warnings:
            print(f"warning: DICTIONARY_DUPLICATE: {warning}", file=sys.stderr)
        if args.strict:
            return _error(EXIT_INPUT, "Warnings are errors under --strict.")
    try:
        plan = build_generation_plan(
            inventory, output_dir, cultures, dictionary=dictionary,
            dictionary_only=args.dictionary_only,
            preserve_technical_names=args.preserve_technical_names,
            replace_existing=args.replace_existing,
            force_replace_file=args.force_replace_file, limits=limits,
        )
    except OutputSafetyError as exc:
        return _error(EXIT_OUTPUT, str(exc))
    except (ValueError, UnicodeDecodeError) as exc:
        return _error(EXIT_VALIDATION, str(exc))
    for culture, coverage in sorted(plan.coverage.items()):
        print(
            f"coverage {culture}: {coverage.percent:.2f}% translated "
            f"({coverage.translated}/{coverage.total}); "
            f"missing={coverage.counts.get('missing', 0)} "
            f"fallback={coverage.counts.get('fallback', 0)}"
        )
        if coverage.percent < args.min_coverage:
            return _error(EXIT_COVERAGE, f"{culture} coverage is below {args.min_coverage:.2f}%.")
        if args.fail_on_missing and (
            coverage.counts.get("missing", 0) or coverage.counts.get("fallback", 0)
        ):
            return _error(EXIT_COVERAGE, f"{culture} has missing or fallback translations.")
    if args.diff or args.dry_run:
        for item in plan.files:
            if item.diff:
                print(item.diff, end="" if item.diff.endswith("\n") else "\n")
    if args.coverage_json:
        report = coverage_json(plan)
        if args.dry_run:
            print(report, end="")
        else:
            try:
                add_text_artifact(plan, args.coverage_json, report)
            except (ValueError, UnicodeDecodeError, OSError) as exc:
                return _error(EXIT_OUTPUT, str(exc))
    if args.dry_run:
        print("dry-run: no files written")
        return 0
    try:
        commit_generation_plan(plan)
    except (ValueError, OSError) as exc:
        return _error(EXIT_OUTPUT, str(exc))
    for item in plan.files:
        print(f"  {item.action}: {item.destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
