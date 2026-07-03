# pbi-translator

Generate Power BI / Fabric TMDL culture files from a semantic model and a
translation dictionary.

Use it when your model contains technical names such as `workspace_id` but your
users should see captions such as `Arbetsyta`, `Workspace`, or any other
culture-specific label.

## What It Does

- Reads a Power BI semantic model saved as TMDL.
- Generates one validated culture file per requested culture.
- Translates captions, descriptions, and display folders for models, tables,
  columns, measures, hierarchies, and hierarchy levels.
- Uses CSV or Fabric SQL as the translation dictionary.
- Lets developers bind several source objects to one shared dictionary key.
- Preserves existing culture files by default, so manual fixes are not
  overwritten accidentally.
- Writes output through a validated, rollback-capable transaction.

## Quick Start

Install the project and run the tests:

```bash
uv sync --frozen --all-extras
uv run --frozen pytest -q
```

Generate Swedish and English culture files:

```bash
uv run pbi-translator translate ./MyModel.SemanticModel \
  --output ./MyModel.SemanticModel \
  --dictionary ./dictionary.csv \
  --cultures sv-SE en-US \
  --preserve-technical-names
```

For a Power BI Project semantic model, this writes to:

```text
MyModel.SemanticModel/definition/cultures/sv-SE.tmdl
MyModel.SemanticModel/definition/cultures/en-US.tmdl
```

`pbi-translator` detects a PBIP `.SemanticModel` output folder and writes under
its `definition` folder. If you pass a plain output directory, it writes to
`<output>/cultures`.

## Dictionary CSV

Use `source` or `source_field` as the lookup key. Add one column per culture:

```csv
source,sv-SE,en-US,domain,owner,description,is_master_data
bpa_results,BPA-resultat,BPA results,BPA,Analytics,Table caption,false
workspace,Arbetsyta,Workspace,Shared,Analytics,Workspace caption,true
workspace_caption,Arbetsyta,Workspace,Shared,Analytics,Shared workspace caption,true
last_run_time,Senaste körning,Last run time,BPA,Analytics,Run timestamp,false
```

Run with a CSV dictionary:

```bash
uv run pbi-translator translate ./MyModel.SemanticModel \
  --output ./MyModel.SemanticModel \
  --dictionary ./dictionary.csv \
  --cultures sv-SE en-US
```

Legacy `sv` and `en` columns are accepted and mapped to `sv-SE` and `en-US`.
Metadata columns such as `domain`, `owner`, `description`, and
`is_master_data` are kept for coverage reports; they do not affect matching.

Conflicting dictionary rows fail the run. Exact duplicates produce warnings,
and warnings become errors with `--strict`.

## Bind Shared Business Terms

Sometimes the physical column name is not the business term you want to
translate. Add a bind marker immediately above the object:

```tmdl
/// {{bind:workspace_caption}}
column workspace_id
```

Then put `workspace_caption` in the dictionary:

```csv
source,sv-SE,en-US
workspace_caption,Arbetsyta,Workspace
```

The generated culture file uses the dictionary value:

```tmdl
column workspace_id
    caption: "Arbetsyta"
```

You can also write the marker as metadata:

```tmdl
description: "{{bind:workspace_caption}}"
```

Bind markers are never emitted as translated descriptions.

## Fallback Behavior

Dictionary and bind mappings always win.

When there is no mapping:

- `sv-SE` can use built-in Swedish phrase and token translations for common
  terms.
- Other cultures preserve the source caption.
- If an object has no caption, the default fallback is a humanized technical
  name, such as `workspace_id` -> `Workspace Id`.

Use this when you want unmapped objects to stay raw:

```bash
--preserve-technical-names
```

That keeps `workspace_id` as `workspace_id`.

Use this when you only want explicit dictionary-backed output:

```bash
--dictionary-only
```

That omits unmapped properties instead of writing fallback captions.

## Preview Before Writing

See exactly what would change:

```bash
uv run pbi-translator translate ./MyModel.SemanticModel \
  --output ./MyModel.SemanticModel \
  --dictionary ./dictionary.csv \
  --cultures sv-SE en-US \
  --dry-run --diff
```

Add a coverage gate:

```bash
uv run pbi-translator translate ./MyModel.SemanticModel \
  --output ./MyModel.SemanticModel \
  --dictionary ./dictionary.csv \
  --cultures sv-SE en-US \
  --coverage-json ./coverage.json \
  --min-coverage 80 \
  --fail-on-missing
```

`--dry-run` performs parsing, dictionary loading, merge, validation, coverage,
and diff generation without writing files. In dry-run mode, coverage JSON is
printed instead of written.

## Existing Culture Files

Existing culture files are merged by default.

- Existing supported values win.
- New generated targets are added.
- Supported stale translations that no longer exist in the source model are
  retained.
- Comments or unknown culture-file constructs cause the run to fail unless you
  explicitly replace the whole file.

Choose replacement behavior:

```bash
--replace-existing     # replace matching supported values
--force-replace-file   # replace the whole culture file
```

Use `--dry-run --diff` before either option.

## Fabric Dictionary Source

Passwordless / managed identity:

```bash
uv run pbi-translator translate ./MyModel.SemanticModel \
  --output ./MyModel.SemanticModel \
  --fabric-server workspace.datawarehouse.fabric.microsoft.com \
  --fabric-database lakehouse_sql \
  --fabric-table dbo.translation_dictionary \
  --fabric-authentication ActiveDirectoryMsi \
  --cultures sv-SE en-US
```

Service principal:

```bash
export PBI_TRANSLATOR_FABRIC_CLIENT_SECRET='stored-by-your-secret-manager'

uv run pbi-translator translate ./MyModel.SemanticModel \
  --output ./MyModel.SemanticModel \
  --fabric-server workspace.datawarehouse.fabric.microsoft.com \
  --fabric-database lakehouse_sql \
  --fabric-table dbo.translation_dictionary \
  --fabric-authentication ActiveDirectoryServicePrincipal \
  --fabric-client-id "$CLIENT_ID" \
  --fabric-client-secret-env PBI_TRANSLATOR_FABRIC_CLIENT_SECRET \
  --cultures sv-SE en-US
```

For wide dictionary tables:

```bash
--fabric-source-column source_field \
--fabric-culture-columns sv-SE=sv en-US=en
```

Culture aliases are canonicalized, so `sv-se=sv` also maps to `sv-SE`.

Secrets are never accepted as raw command arguments. Use environment variables
or an owner-only, non-symlink file selected with
`--fabric-connection-string-file`.

## Safety Model

Before writing, the CLI rejects:

- empty or malformed TMDL;
- duplicate supported objects;
- unsafe culture tags;
- symlinked source files and directories;
- output symlink ancestors or destination files;
- over-limit TMDL, CSV, Fabric, or generated content;
- generated culture documents that fail structural validation.

Writes are staged, validated, committed in-place, and rolled back if any file
fails during the transaction.

Exit codes:

```text
2  usage or configuration error
3  invalid input
4  coverage policy failure
5  provider failure
6  generated or existing culture-file validation failure
7  output transaction failure
```

## Full CLI Shape

Common options:

```text
--cultures CULTURE...
--dictionary PATH
--dictionary-only
--dictionary-normalize-separators
--dictionary-prefix-replace
--preserve-technical-names
--dry-run
--diff
--replace-existing
--force-replace-file
--coverage-json PATH
--min-coverage PERCENT
--fail-on-missing
--strict
```

Resource limits are exposed as `--max-*` options and must remain positive.

## Development Checks

Run the local gate:

```bash
uv run --frozen pytest -q
uv run --frozen ruff check .
uv run --frozen mypy
uv run --frozen bandit -c pyproject.toml -r src
uv run --frozen pip-audit
```

The project uses `uv.lock` for reproducible development and CI installs. Update
it deliberately with `uv lock`, and use `--frozen` in automation.
