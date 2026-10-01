"""Static contracts for the distributable Azure Pipelines template and consumer."""

from pathlib import Path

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
    assert 'python -m pip install "$(translatorRepoPath)[fabric]"' in template
    assert "--fabric-authentication ActiveDirectoryServicePrincipal" in template
    assert "--fabric-client-secret-env PBI_TRANSLATOR_FABRIC_CLIENT_SECRET" in template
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
        ("--fabric-culture-column", "$FABRIC_CULTURE_COLUMN"),
        ("--fabric-translation-column", "$FABRIC_TRANSLATION_COLUMN"),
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

    assert "PBI_TRANSLATOR_FABRIC_CLIENT_SECRET: $(fabricClientSecret)" in template
    assert (
        'require_config fabricClientSecret "${PBI_TRANSLATOR_FABRIC_CLIENT_SECRET:-}"'
        in template
    )
    assert 'echo "Required pipeline configuration is missing: $name"' in template
    assert 'echo "$value"' not in template
    assert 'if [[ "${FABRIC_ACTIVE_COLUMN:-}" == \'$(\'* ]]; then' in template
    assert 'if [ -n "${FABRIC_ACTIVE_COLUMN:-}" ]; then' in template



def test_description_mapping_is_optional_and_runtime_bound():
    template = TEMPLATE.read_text(encoding="utf-8")
    assert "FABRIC_DESCRIPTION_COLUMNS: $(fabricDescriptionColumns)" in template
    assert "FABRIC_DESCRIPTION_COLUMNS=\"\"" in template
    assert 'if [ -n "${FABRIC_DESCRIPTION_COLUMNS:-}" ]; then' in template
    assert 'fabric_args+=(--fabric-description-columns "${description_column_args[@]}")' in template
    assert "require_config fabricDescriptionColumns" not in template
