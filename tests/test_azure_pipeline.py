"""Static contracts for the distributable Azure Pipelines template and consumer."""

import json
import os
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONSUMER = ROOT / ".azure" / "azure-pipelines.semanticmodel-translations.yml"
EXAMPLE = ROOT / ".azure" / "examples" / "azure-pipelines.semanticmodel-translations.yml"
TEMPLATE = ROOT / ".azure" / "templates" / "semanticmodel-translations.v1.stage.yml"


def test_consumer_is_minimal_and_semantic_model_scoped():
    consumer = CONSUMER.read_text(encoding="utf-8")

    assert '      - "*.SemanticModel/**"' in consumer
    assert '      - "**/*.SemanticModel/**"' in consumer
    assert '      - "translation/*"' in consumer
    assert "pr: none" in consumer
    assert "repository: pbiTranslator" in consumer
    assert "type: git" in consumer
    assert "ref: refs/tags/v1" in consumer
    assert (
        "template: /.azure/templates/semanticmodel-translations.v1.stage.yml@pbiTranslator"
        in consumer
    )
    assert "extends:" in consumer

    for implementation_detail in (
        "bash:",
        "checkout:",
        "odbcinst",
        "pbi-translator translate",
        "git push",
        "pullrequests?api-version",
        "fabricClientSecret",
    ):
        assert implementation_detail not in consumer


def test_distributable_example_matches_the_canonical_consumer():
    canonical = CONSUMER.read_text(encoding="utf-8")
    example = EXAMPLE.read_text(encoding="utf-8")

    for contract_line in (
        '      - "*.SemanticModel/**"',
        '      - "**/*.SemanticModel/**"',
        "repository: pbiTranslator",
        "ref: refs/tags/v1",
        "template: /.azure/templates/semanticmodel-translations.v1.stage.yml@pbiTranslator",
    ):
        assert contract_line in canonical
        assert contract_line in example
    assert "bash:" not in example


def test_template_owns_the_fabric_translation_implementation():
    template = TEMPLATE.read_text(encoding="utf-8")

    assert "trigger:" not in template
    assert "pr: none" not in template
    assert "resources:" not in template
    assert "checkout: self" in template
    assert "checkout: pbiTranslator" in template
    assert "persistCredentials: true" in template
    assert "fetchDepth: 0" in template
    assert "uv sync --locked --extra fabric" in template
    assert 'workingDirectory: "$(translatorRepoPath)"' in template
    assert "##vso[task.prependpath]$(translatorRepoPath)/.venv/bin" in template
    assert "--only-binary=:all: --require-hashes" in template
    assert "--fabric-authentication ActiveDirectoryServicePrincipal" in template
    assert "--fabric-client-secret-env FABRIC_CLIENT_SECRET" in template
    assert "--fabric-client-secret " not in template
    assert "ODBC Driver 18 for SQL Server" in template
    assert 'work_branch="translation/${BUILD_BUILDID}"' in template
    assert 'git push origin "HEAD:refs/heads/$work_branch"' in template
    assert "pullrequests?api-version=7.1-preview.1" in template

    for option, environment_variable in (
        ("--fabric-server", "$FABRIC_SERVER"),
        ("--fabric-database", "$FABRIC_DATABASE"),
        ("--fabric-table", "$FABRIC_TABLE"),
        ("--fabric-client-id", "$FABRIC_CLIENT_ID"),
        ("--fabric-source-column", "$FABRIC_SOURCE_COLUMN"),
    ):
        assert f'{option} "{environment_variable}"' in template


def test_template_parameters_are_non_secret_and_runtime_values_are_redacted():
    template = TEMPLATE.read_text(encoding="utf-8")
    parameters = template.split("stages:", maxsplit=1)[0]

    assert "name: pythonVersion" in parameters
    assert "name: cultures" in parameters
    for forbidden in (
        "fabricServer",
        "fabricDatabase",
        "fabricTable",
        "fabricClientId",
        "fabricClientSecret",
    ):
        assert f"name: {forbidden}" not in parameters

    assert "FABRIC_CLIENT_SECRET: $(FABRIC-CLIENT-SECRET)" in template
    assert 'require_config fabricClientSecret "${FABRIC_CLIENT_SECRET:-}"' in template
    assert 'echo "Required pipeline configuration is missing: $name"' in template
    assert 'echo "$value"' not in template
    assert 'if [[ "${FABRIC_ACTIVE_COLUMN:-}" == \'$(\'* ]]; then' in template
    assert 'if [ -n "${FABRIC_ACTIVE_COLUMN:-}" ]; then' in template



def test_description_mapping_is_optional_and_runtime_bound():
    template = TEMPLATE.read_text(encoding="utf-8")
    assert "FABRIC_DESCRIPTION_COLUMNS: $(fabricDescriptionColumns)" in template
    assert "FABRIC_DESCRIPTION_COLUMNS=\"\"" in template
    assert "${FABRIC_DESCRIPTION_COLUMNS:-en-US=description sv-SE=descriptionSvSE}" in template
    assert 'fabric_args+=(--fabric-description-columns "${description_column_args[@]}")' in template
    assert "require_config fabricDescriptionColumns" not in template


def test_model_scope_parameter_is_forwarded_by_both_consumers():
    for path in (CONSUMER, EXAMPLE):
        consumer = path.read_text(encoding="utf-8")
        assert "name: semanticModels" in consumer
        assert "default: []" in consumer
        assert "semanticModels: ${{ parameters.semanticModels }}" in consumer
    template = TEMPLATE.read_text(encoding="utf-8")
    assert "SEMANTIC_MODELS_JSON: ${{ convertToJson(parameters.semanticModels) }}" in template


@pytest.mark.parametrize(
    ("selection", "expected", "success", "description_override"),
    [
        ([], ["./Other.SemanticModel", "./nested/Sales model.SemanticModel"], True, ""),
        (
            ["nested/Sales model.SemanticModel"],
            ["./nested/Sales model.SemanticModel"],
            True,
            "en-US=customEnglish sv-SE=customSwedish",
        ),
        (["Other.SemanticModel", "Other.SemanticModel"], ["./Other.SemanticModel"], True, ""),
        (["Missing.SemanticModel"], [], False, ""),
        (["../Outside.SemanticModel"], [], False, ""),
        (["/Outside.SemanticModel"], [], False, ""),
        (["nested"], [], False, ""),
        ("Other.SemanticModel", [], False, ""),
        ([123], [], False, ""),
        (["escape.SemanticModel"], [], False, ""),
    ],
)
def test_pipeline_executes_only_selected_models(
    tmp_path, selection, expected, success, description_override
):
    """Execute the actual generation Bash with a logging translator and Git stub."""
    repo = tmp_path / "repo"
    repo.mkdir()
    for model in ("Other.SemanticModel", "nested/Sales model.SemanticModel"):
        (repo / model / "definition/cultures").mkdir(parents=True)
    outside = tmp_path / "Outside.SemanticModel"
    outside.mkdir()
    if selection == ["escape.SemanticModel"]:
        (repo / "escape.SemanticModel").symlink_to(outside, target_is_directory=True)
    binaries = tmp_path / "bin"
    binaries.mkdir()
    for name, body in {
        "git": 'printf "git %s\\n" "$*" >> "$CALL_LOG"',
        "pbi-translator": (
            'printf "%s\\n" "$2" >> "$MODEL_LOG"\n'
            'printf "%s\\n" "$@" >> "$TRANSLATOR_LOG"'
        ),
    }.items():
        executable = binaries / name
        executable.write_text("#!/bin/bash\n" + body + "\n", encoding="utf-8")
        executable.chmod(0o755)
    template = TEMPLATE.read_text(encoding="utf-8")
    script = template.split("          - bash: |\n")[3].split("            displayName:")[0]
    script = textwrap.dedent(script)
    environment = dict(os.environ)
    environment.update({
        "PATH": str(binaries) + os.pathsep + os.environ["PATH"],
        "BUILD_SOURCEBRANCH": "refs/heads/dev", "BUILD_BUILDID": "42",
        "SEMANTIC_MODELS_JSON": json.dumps(selection), "CULTURES": "sv-SE en-US",
        "CALL_LOG": str(tmp_path / "git.log"), "MODEL_LOG": str(tmp_path / "models.log"),
        "TRANSLATOR_LOG": str(tmp_path / "translator.log"),
        "FABRIC_DESCRIPTION_COLUMNS": description_override or "$(fabricDescriptionColumns)",
    })
    for name in ("FABRIC_SERVER", "FABRIC_DATABASE", "FABRIC_TABLE", "FABRIC_CLIENT_ID",
                 "FABRIC_SOURCE_COLUMN", "FABRIC_CLIENT_SECRET"):
        environment[name] = "configured"
    test_sentinel = "test-secret-value"
    environment["FABRIC_CLIENT_SECRET"] = test_sentinel
    bash = shutil.which("bash")
    assert bash is not None
    result = subprocess.run(  # noqa: S603 - execute the repository pipeline script.
        [bash, "-c", script], cwd=repo, env=environment, capture_output=True, text=True,
    )
    assert (result.returncode == 0) is success, result.stderr
    model_log = tmp_path / "models.log"
    assert (model_log.read_text().splitlines() if model_log.exists() else []) == expected
    git_log = tmp_path / "git.log"
    calls = git_log.read_text().splitlines() if git_log.exists() else []
    assert [call for call in calls if call.startswith("git add ")] == [
        f"git add -- {model}/definition/cultures" for model in expected
    ]
    if not success:
        assert calls == []
        assert "semanticModels" in result.stderr
    else:
        args = (tmp_path / "translator.log").read_text().splitlines()
        descriptions = (description_override or "en-US=description sv-SE=descriptionSvSE").split()
        assert args.count("--fabric-culture-columns") == len(expected)
        assert args.count("--fabric-description-columns") == len(expected)
        for index, value in enumerate(args):
            if value == "--fabric-culture-columns":
                assert args[index + 1:index + 3] == ["sv-SE=svSE", "en-US=enUS"]
            if value == "--fabric-description-columns":
                assert args[index + 1:index + 3] == descriptions
        assert test_sentinel not in args
