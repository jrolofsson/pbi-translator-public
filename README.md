# pbi-translator

## Purpose

Generate Power BI and Fabric TMDL culture files from semantic models and a translation dictionary.

## Ownership and contact

| Responsibility | Team or contact |
|---|---|
| Technical owner | Data Platform Team  |
| Business/data owner | Data Platform Team |
| Support and access requests | Data Platform Team |

## Repository contents

| Path | Purpose |
|---|---|
| `src/pbi_translator` | Translator implementation. |
| `pbi_translator` | Package entry points. |
| `tests` | Automated translator and pipeline tests. |
| `sample` | Example semantic models and dictionary. |
| `.azure` | Azure Pipelines templates and examples. |
| `scripts` | Supporting validation and Fabric smoke-test tools. |

## Branches

| Repository branch | Purpose |
|---|---|
| `main` | |

## Working with this repository

### Prerequisites

Obtain repository access, the supported development tools, and any required workspace, source, or service access from the owner. Do not store credentials in Git.

### Make a change

Change the relevant source and tests, update the maintained documentation, and follow the release guidance below. Do not publish packages without authorization.

### Validate

See the existing documentation below and `tests/` for translator validation and test commands. Live Fabric verification is separate.

### Review and deploy

Confirm the repository review process, deployment or publication mechanism, target, and approvals with the technical owner. The presence of assets does not prove deployment.

## Operations and troubleshooting

## Related documentation

See the existing repository documentation and the shared `data-platform-docs` repository.

## Existing detailed repository guidance

The following repository-specific material is retained for reference.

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
    caption: Arbetsyta
```

Generated cultures use `cultureInfo` and Microsoft's compact translation layout.
Ordinary captions, colons (`Revenue: net`), internal double quotes and unmatched
edge quotes are emitted without wrappers. Leading/trailing whitespace and values
whose first and last characters are double quotes require quoted wrappers; embedded
quotes inside wrappers are doubled. Existing quoted captions remain readable.
Empty translations are omitted. Text properties must fit on one line: carriage
returns, line feeds and unsupported control characters fail before output writes.

**Fix for upstream ignoring case-only column captions:** when a column name and
caption differ only by letter case, the generator appends one ASCII space and
quotes the caption. For example, column `customer` with caption `Customer` emits
`caption: "Customer "`. This also applies to captions preserved during a merge;
repeated runs do not add more spaces. Exact matches and other properties or
object kinds keep their existing serialization.

You can also write the marker as metadata:

```tmdl
description: "{{bind:workspace_caption}}"
```

Bind markers are never emitted as translated descriptions.

To bind a separate description for the same glossary key, pair the caption
marker with `{{bind_description}}`. The comment order does not matter:

```tmdl
/// {{bind:workspace_caption}}
/// {{bind_description}}
column workspace_id
```

Use `{{bind_description:workspace_caption}}` when you want to specify the key
explicitly, including a different key or an object without a caption binding.
The property form also works inside an object:

```tmdl
description: "{{bind_description:workspace_caption}}"
```

Supported markers are `{{bind:KEY}}` (or `{{bind:caption:KEY}}`) for captions,
`{{bind_display_folder:KEY}}` for display folders, and `{{bind_description:KEY}}`
for descriptions. The short `{{bind_description}}` form reuses a caption binding
on the same object; in a property it requires that caption binding to be already
attached. Keys contain letters, digits, underscores, dots or hyphens and start
with a letter or digit. The existing `{{bind:displayFolder:KEY}}` form remains
supported as an alias. Without an explicit display-folder binding, no folder
translation is generated, even when the dictionary or built-in translations
contain a matching value. For example:

```tmdl
/// {{bind:belopp}}
/// {{bind_display_folder:amount_folder}}
column belopp
    displayFolder: Belopp
```

Remove the folder binding to retain the source folder name.

Place contiguous `///` marker comments immediately above the object at the same
indentation, with no blank lines or unrelated comments between them. Property
markers belong inside the object. Invalid markers, misplaced or dangling markers,
and short description markers without a caption key fail generation with a source
file and line number.

Every explicitly bound property must have a nonblank dictionary value for **every
requested culture**. Missing keys or values fail generation even when source text
or existing translations are available. Failure leaves culture files, backups and
coverage reports unchanged; dry runs validate these requirements too. Unbound
objects retain the fallback behavior described below.

For CSV dictionaries, use explicit `description:CULTURE` headers:

```csv
source,en-US,sv-SE,description:en-US,description:sv-SE
workspace_caption,Workspace,Arbetsyta,Workspace identifier,Identifierare för arbetsytan
```

The ordinary `description` CSV header is metadata. Caption and description
values have independent conflicts and provenance. With description columns
configured, description bindings resolve only through those columns. Dictionaries
without separate description columns use the shared dictionary lookup namespace.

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

Previously generated folder translations may remain in existing culture files
when merging with default settings. To remove them, use `--replace-existing`
for matching model objects, edit the existing culture files, or use
`--force-replace-file` to regenerate the whole file (which also removes other
existing translations not regenerated). Use `--dry-run --diff` before replacing.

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

To read existing glossary columns `description` (English) and `descriptionSvSE`
(Swedish), add:

```bash
--fabric-description-columns en-US=description sv-SE=descriptionSvSE
```

This option works with either tall or wide caption schemas. Descriptions use
`--fabric-source-column` as their key, just like captions; set that option to
`bind_marker` if that is your glossary's key column. For example, a wide table
can use:

```bash
--fabric-source-column bind_marker \
--fabric-culture-columns en-US=caption sv-SE=captionSvSE \
--fabric-description-columns en-US=description sv-SE=descriptionSvSE
```

With the option omitted, no additional database columns are queried. Mapped
NULL descriptions remain missing, and NULL captions do not discard valid
descriptions. In tall tables, identical descriptions repeated across the
caption-culture rows are expected and do not produce duplicate warnings.

Secrets are never accepted as raw command arguments. Use environment variables
or an owner-only, non-symlink file selected with
`--fabric-connection-string-file`.

## Cross-repository Azure Pipeline with Fabric SQL

The executable workflow is centrally maintained in
`.azure/templates/semanticmodel-translations.v1.stage.yml`. Each semantic-model
repository copies only the minimal consumer from
`.azure/examples/azure-pipelines.semanticmodel-translations.yml`. The consumer
owns its `dev` and `.SemanticModel/**` trigger, declares this repository as
`pbiTranslator`, and extends the shared template. Azure Pipelines requires
triggers to remain in the main consumer YAML; triggers in templates are not
applied.

Update the repository resource before adding the consumer to a model repo:

```yaml
resources:
  repositories:
    - repository: pbiTranslator
      type: git
      name: pbi-translator                 # same Azure DevOps project
      # name: Platform/pbi-translator      # another project, same organization
      ref: refs/tags/v1                    # approved tag or commit SHA

extends:
  template: /.azure/templates/semanticmodel-translations.v1.stage.yml@pbiTranslator
  parameters:
    pythonVersion: "3.12"
    cultures: "sv-SE en-US"
    semanticModels:
      - Sales.SemanticModel
      - Models/Finance.SemanticModel
```

Pin `ref` to a reviewed release tag or 40-character commit SHA. Avoid a moving
feature branch: template repositories are resolved when a run starts, so a
moving ref could change every consumer without a change in its own repository.
The `v1` filename is the major contract; a future breaking interface should use
a new versioned template.

On the first run, authorize the pipeline to use the `pbiTranslator` repository.
For cross-project access, grant the consuming project's Build Service identity
**Read** on the translator repository. In each consumer repository, grant its
Build Service identity **Contribute**, **Create branch**, and **Contribute to
pull requests**. Enable scripts to access the OAuth token so the template can
call the Azure Repos pull-request API.

Define these non-secret runtime values in Azure DevOps Pipeline settings.
Alternatively, reference an authorized variable group from the consumer and
keep the same variable names. They are intentionally not template parameters:
environment-specific values should resolve at runtime, and template parameters
must never be used as secret storage.

| Variable | Meaning | Requirement |
| --- | --- | --- |
| `fabricServer` | Fabric SQL endpoint hostname | Required |
| `fabricDatabase` | Warehouse or lakehouse SQL database | Required |
| `fabricTable` | Qualified tall-schema dictionary table | Required |
| `fabricClientId` | Microsoft Entra service-principal application ID | Required |
| `fabricSourceColumn` | Source text/key column | Required |
| `fabricCultureColumn` | Culture tag column | Required |
| `fabricTranslationColumn` | Translated value column | Required |
| `fabricActiveColumn` | Optional column whose active rows equal `1` | Optional; omit when unused |
| `fabricDescriptionColumns` | Space-separated description mappings, e.g. `en-US=description sv-SE=descriptionSvSE` | Optional; omit to retain caption-only database reads |

For the CLI's conventional tall schema, set the three column variables to
`source_text`, `target_culture`, and `translated_text`, respectively. The
template's `cultures` parameter defaults to `sv-SE en-US` and can be overridden
in the minimal consumer.

For glossary descriptions, set runtime variable `fabricDescriptionColumns` to
`en-US=description sv-SE=descriptionSvSE` and add explicit description markers
to the source TMDL. The shared template passes the mappings to
`--fabric-description-columns`. Undefined or empty variables leave the previous
query unchanged; use a translator repository ref containing this feature.

Create `fabricClientSecret` as a **secret** pipeline variable. The pipeline maps
it to `PBI_TRANSLATOR_FABRIC_CLIENT_SECRET` only for the translation step; the
secret is not passed on the command line or included in validation errors.
Grant the service principal permission to connect to the Fabric SQL endpoint
and select from the configured dictionary table.

The table uses the tall shape expected by the CLI: one source, culture, and
translation per row. Set `fabricActiveColumn` only when the table has an
active-row flag; leaving the variable undefined is supported. The pipeline
installs the project's `[fabric]` dependency and checks for Microsoft ODBC
Driver 18, installing it from Microsoft's Ubuntu package feed when the hosted
image does not already provide it.

The consumer trigger is path-filtered to root or nested `.SemanticModel`
changes on `dev` and excludes generated `translation/*` branches. Updating the
Fabric dictionary or its upstream glossary does **not** by itself start this
pipeline. To refresh translations after a glossary change, either queue the
pipeline manually or commit a relevant semantic-model change to `dev`. A
qualifying run regenerates the selected models using current Fabric rows and
`--replace-existing`. Set the consumer's `semanticModels` parameter default to a
list of exact repository-relative `.SemanticModel` directory paths (spaces are
supported), or override it when queuing a run. The default `[]` includes every
model for compatibility. Invalid or missing paths fail before translation;
wildcards, absolute paths, and paths outside the repository are unsupported.
Only selected models' culture files are staged. This run scope is independent
of CI path filters; narrow those separately if needed.

Generated files are pushed to `translation/<build-id>` and proposed through a
pull request to the triggering branch. Merge that PR before the refreshed
translations become part of the target branch. If automatic glossary-driven
refreshes are required, operational owners can separately choose either a
scheduled pipeline run or a glossary/Fabric event webhook that calls the Azure
DevOps Run Pipeline API. This repository intentionally does not select or
configure either trigger policy.

For a first-run validation, queue the consumer manually and confirm that both
repositories are checked out. Verify first that missing configuration fails
with only the variable name, then supply the authorized values and secret. A
run with changed translations should push `translation/<build-id>` in the
consumer repository and open a PR to the triggering branch; a no-change run
should finish successfully without opening a PR.

### Fabric SQL troubleshooting

Fabric provider failures identify only the operation phase (`connect` or
`query`), a strictly validated SQLSTATE when available, and safe next steps.
Raw ODBC messages and configured endpoint, database, table, client, and secret
values are intentionally omitted.

Transient connection failures (`08xxx`, `HYT00`, or `HYT01`) are retried up
to three times after the initial attempt, with delays of 1, 2, and 4 seconds.
Each attempt uses the configured connection timeout (30 seconds by default).
Other connection failures and query failures are not retried.

- `IM002` or `IM003`: install or register Microsoft ODBC Driver 18.
- `08xxx`, `HYT00`, or `HYT01`: check DNS, endpoint reachability, firewall
  rules, and timeout settings.
- `28000` or `FAxxx`: verify the service-principal credentials and Microsoft
  Entra authentication setup.
- `3D000` or `42501`: verify the database selection and Fabric item access.
- `42S02`, `42S22`, `37000`, or `42000`: verify dictionary table and column
  identifiers and SQL permissions.

An unrecognized or malformed state produces a generic redacted diagnostic.
Use secure administrator-side diagnostics when deeper investigation is needed;
do not copy raw connection errors into pipeline logs.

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
