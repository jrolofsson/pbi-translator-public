# Master Plan

This is the living record of product initiatives for `pbi-translator`.

## Active Initiatives

### Security updates (2026-12-10)

**Status:** Approved for implementation in the security-updates worktree.

- Replace pip-audit with uv's lockfile audit if that removes the flagged
  scanner dependencies. Keep Python 3.10 application support and verify the
  resulting lockfile against live advisories.
- Pin GitHub Actions to verified release commit SHAs, scope workflow
  permissions to the jobs that use them, and configure Dependabot for uv.
- Install the Fabric CLI in Azure from the checked-out translator's lockfile.
  Update executable pipeline tests for the existing runtime variable contract.
- Enforce CSV and TMDL byte budgets while reading regular files, including
  the aggregate TMDL limit. Add regression coverage for post-check file growth.
- Verify with the full test suite, dependency and source scans, and a local
  run of the locked Fabric installation. Record any hosted checks left open.

### Fix: Upstream ignores column captions that differ only by case (2026-10-30)

**Status:** Implemented and independently verified locally. Live upstream
acceptance remains untested; the full suite retains 13 pre-existing Azure
pipeline failures unrelated to this fix.

When a translated column caption differs from its technical column name only
by letter case, upstream ignores the caption. Append one trailing ASCII space
and serialize the caption in double quotes so that the intended casing survives.
For example, column `customer` with caption `Customer` emits
`caption: "Customer "`.

Acceptance criteria:

- Apply this specific workaround only to column captions whose value differs
  from the column name but compares equal without case; leave exact matches,
  unrelated translations, other object kinds, and other properties unchanged.
- Preserve the trailing space and required quotes in fresh output and during
  existing-culture merges and replacement; repeated generation adds no spaces.
- Mark the implementation explicitly as a fix for this upstream case-only
  column-caption issue and document the output behavior.
- Cover both casing directions, mixed case, existing whitespace, and quoted
  names/captions with regression tests, plus a live CLI rerun demonstration.

Decision log:

- DEC-CAPTION-004: Apply the workaround through shared property serialization
  for fresh emission and merge rendering, keeping dictionary values and
  translation lookup unchanged. This also fixes unpadded captions preserved
  from existing cultures; the TMDL value encoder quotes the trailing whitespace.
- Use an isolated worktree; keep all existing initiatives intact. Referenced
  global planner/dispatch documents are absent in this environment. GitHub issue
  linkage is unavailable at planning time; this record supplies the scoped
  implementation contract without inventing an issue identifier.

### Amendment: Explicit semantic-model pipeline scope (2026-10-19)

User authorizes an optional `semanticModels` object-list parameter in the shared
stage and both consumers, overriding REQ-NOGO-003 / DEC-PIPELINE-005 only for
explicitly configured runs. Empty lists retain discovery of all models. Entries
are exact repository-relative `.SemanticModel` directory paths; invalid paths
fail before translation. Translation and staging use the same selected list.
Document the interface and verify selection, defaults, spaces, and invalid paths
with executable pipeline-script tests. Work occurs in the current checkout as
explicitly requested; no worktree or commit is authorized.

### Fabric SQL-backed Azure translation pipeline

**Status:** Implementation and safe diagnostics complete; independent pipeline
verification pending.

Replace the sample CSV dictionary used by the Azure Pipeline with a Fabric SQL
analytics endpoint while keeping credentials out of source and command-line
arguments.

Acceptance criteria:

- Install the local package with its `fabric` dependency group and ensure ODBC
  Driver 18 is available on the Microsoft-hosted Ubuntu agent.
- Authenticate with `ActiveDirectoryServicePrincipal`, taking the client secret
  only from the secret `fabricClientSecret` pipeline variable.
- Expose server, database, table, client ID, tall-schema column names, and the
  optional active column as pipeline configuration.
- Fail before translation when required configuration is missing, without
  printing secret values.
- Generate the same culture-file branch and PR flow, with PR text that names
  Fabric SQL as the dictionary source.
- Protect the contract with static tests and document operator setup.
- Prove repeated Fabric-backed runs requery the dictionary and replace an
  existing generated translation with the latest value.

Operational diagnosis:

- Translation freshness is run-triggered, not source-event-driven. The current
  `dev` trigger watches only `.SemanticModel` paths, so Fabric or glossary-only
  changes require a manual run, a qualifying model commit, or separately
  chosen automation. A successful run still requires its generated
  `translation/<build-id>` pull request to be merged.

Decision log:

- Use the CLI's existing tall-schema Fabric provider rather than exporting SQL
  rows to an intermediate CSV.
- Pass all pipeline values through the step environment to avoid interpolating
  operator-controlled values into Bash source.
- Leave externally configured Fabric variables undeclared in root YAML so
  Azure DevOps Pipeline settings or an authorized variable group can supply
  them without YAML precedence silently overriding operator configuration.
- Probe for ODBC Driver 18 first, then install only when the hosted image lacks
  it; `ubuntu-latest` does not guarantee Microsoft SQL tooling.
- Classify Fabric provider failures only by fixed phase and strictly validated
  SQLSTATE. Suppress exception chaining and use canned guidance so raw ODBC
  text and endpoint, object, identity, or secret values never enter user-facing
  diagnostics, representations, or Fabric dictionary provenance.
- Keep trigger policy outside this sample pipeline until operational owners
  choose between scheduling and event-driven Run Pipeline API/webhook
  automation; document both options without silently selecting one.

### Initiative: Cross-repository Azure Pipelines template

**Status:** Implemented and locally verified; authorized Azure DevOps run pending.
**Started:** 2026-09-30.
**Goal:** Let each semantic-model repository invoke the translator through a
small Azure Pipeline while this repository owns and versions the shared Fabric
SQL translation implementation.

Today the sample combines repository-specific trigger policy with the complete
translation job. Copying that file into every in-scope repository would make
authentication, dependency installation, diagnostics, and PR behavior drift.
This extension separates those concerns without changing the established
translation branch and pull-request workflow.

**Dominant constraint:** Maintainability, followed by secret safety and
reliability.

#### Goals

- REQ-GOAL-001: A consuming repository contains only its semantic-model CI
  trigger, translator repository reference, configuration binding, and one
  shared-template invocation.
- REQ-GOAL-002: Fabric SQL authentication, ODBC setup, translation, generated
  branch push, and pull-request creation have one implementation in the
  translator repository.
- REQ-GOAL-003: Existing redaction guarantees and the
  `translation/<build-id>` to triggering-branch PR flow remain unchanged.

#### Non-goals

- REQ-NOGO-001: Triggering from Fabric/glossary changes; this remains a manual,
  scheduled, or separately event-driven concern.
- REQ-NOGO-002: Cross-organization, GitHub, or Bitbucket template consumption;
  the first contract targets Azure Repos Git repositories in one Azure DevOps
  organization.
- REQ-NOGO-003: Translating only the model directories changed by a commit;
  each qualifying run continues to requery Fabric and regenerate every
  `.SemanticModel` folder in the consuming repository for deterministic
  freshness.
- REQ-NOGO-004: Moving service-principal secrets into YAML or compile-time
  template parameters.

#### Requirements and acceptance criteria

- REQ-P0-001: Extract the implementation into a versioned stage template under
  `.azure/templates/` with no `trigger`, `pr`, or repository-name policy.
  Acceptance: Given an authorized translator repository resource with the
  required alias, when a consumer includes the stage template, then the
  expanded pipeline performs the current Fabric-backed translation workflow.
- REQ-P0-002: Supply a distributable minimal consumer pipeline whose CI trigger
  includes root and nested `*.SemanticModel/**` paths, excludes
  `translation/*` branches, disables YAML PR triggers, declares the translator
  repository resource, and invokes the template as
  `template: <path>@pbiTranslator`.
  Acceptance: Changes outside `.SemanticModel` folders do not satisfy its CI
  path filter, while root or nested semantic-model changes on an included
  branch do.
- REQ-P0-003: Preserve the current runtime configuration names for Fabric
  server, database, table, client ID, tall-schema columns, optional active
  column, cultures, and the secret `fabricClientSecret`.
  Acceptance: Missing required values fail with names-only diagnostics; the
  client secret is mapped only to
  `PBI_TRANSLATOR_FABRIC_CLIENT_SECRET`, is never a command argument or emitted
  value, and is never declared as a template parameter.
- REQ-P0-004: Preserve multi-checkout and write behavior against the consuming
  repository (`checkout: self`, persisted credentials, complete history) while
  installing the translator from the `pbiTranslator` checkout.
  Acceptance: Generated cultures are committed and pushed to
  `translation/<build-id>` in the consuming repository and its Azure DevOps
  repository receives the PR targeting the triggering branch.
- REQ-P0-005: Protect both halves of the contract with static tests and update
  operator documentation for repository authorization, variable setup,
  template version selection, Build Service permissions, and first-run
  validation.
  Acceptance: Tests distinguish the trigger-free stage template from the
  implementation-free consumer pipeline and the README provides a complete
  same-organization Azure Repos setup example.
- REQ-P1-001: Give `pythonVersion` and `cultures` explicit template parameters
  with backward-compatible defaults; keep environment-specific connection
  values as runtime variables or an authorized variable group in the consumer
  project.
- REQ-P2-001: Allow a future breaking contract to be added beside this one as a
  new major-version template rather than silently changing existing consumers.

#### Interface contracts

**Contract: translator-owned stage template**

- Location: `.azure/templates/semanticmodel-translations.v1.stage.yml`.
- Included by: a consumer pipeline via
  `stages: - template: /.azure/templates/semanticmodel-translations.v1.stage.yml@pbiTranslator`.
- Parameters: `pythonVersion` (string, default `3.12`) and `cultures` (string,
  default `sv-SE en-US`).
- Runtime-variable inputs: `fabricServer`, `fabricDatabase`, `fabricTable`,
  `fabricClientId`, `fabricSourceColumn`, `fabricCultureColumn`,
  `fabricTranslationColumn`, optional `fabricActiveColumn`, and secret
  `fabricClientSecret`.
- Repository contract: the consumer declares the translator resource with the
  fixed alias `pbiTranslator`; `self` is always the consuming semantic-model
  repository.
- Output behavior: no generated changes is a successful no-op; otherwise push
  `translation/<build-id>` and create an Azure Repos PR to the triggering
  branch.

**Contract: minimal consumer pipeline**

- Location: `.azure/examples/azure-pipelines.semanticmodel-translations.yml`
  in this repository, copied into each consuming repository.
- Owns: branch/path trigger, `pr: none`, the `pbiTranslator` repository resource
  (using `Project/Repository` when cross-project), an optional authorized
  variable-group reference, and template parameters.
- Does not own: Bash/Python implementation, ODBC installation, CLI arguments,
  Git commit/push logic, PR request construction, or secret interpolation.
- Test expectation: static tests prove the path filters and alias/template
  linkage, and prove the consumer contains none of the shared implementation.

#### Architectural decisions and tradeoffs

- DEC-PIPELINE-001: Use an included stage template rather than copying the full
  pipeline or publishing a package-only wrapper. This leaves unsupported
  trigger syntax in the main consumer YAML while centralizing every executable
  step. Addresses REQ-P0-001 and REQ-P0-002.
- DEC-PIPELINE-002: Use Azure Repos `resources.repositories` and a fixed
  `pbiTranslator` alias. Repositories in another project in the same
  organization use `Project/Repository`; cross-organization access is deferred
  because it requires a service connection and a broader trust model.
  Addresses REQ-P0-002 and REQ-P0-004.
- DEC-PIPELINE-003: Version the contract in the template path and document
  pinning the repository resource `ref` to an approved release tag or commit.
  Pinning needs an explicit release step but avoids an unreviewed `main` change
  altering all consuming pipelines. Addresses REQ-P0-005 and REQ-P2-001.
- DEC-PIPELINE-004: Parameters carry only non-secret, stable tuning values;
  Fabric connection values remain runtime variables and the client secret
  remains a secret runtime variable. This makes the interface slightly less
  self-describing but avoids treating Azure template parameters as secrets.
  Addresses REQ-P0-003 and REQ-P1-001.
- DEC-PIPELINE-005: Keep path triggers in each consumer and continue scanning
  all `.SemanticModel` folders after a qualifying change. Azure Pipelines does
  not support triggers in template files, and full regeneration preserves the
  existing run-level freshness contract. Addresses REQ-P0-002 and
  REQ-NOGO-003.

Research gate: official Azure Pipelines documentation confirms that external
repository templates use `resources.repositories` plus `path@alias`, that a
different project in the same organization uses a project-qualified repository
name, that template repositories can be pinned by ref, and that triggers must
remain in the main pipeline YAML. No additional domain research is required.

#### Implementation and test waves

##### Initiative summary

- **Total items:** 3.
- **Critical path:** 2 waves (`W1-1` -> `W2-1` or `W1-2` -> `W2-1`).
- **Max width:** 2 items in Wave 1.
- **Gates:** 0 review, 0 approve; release-tag creation remains a later Guardian
  action requiring the normal repository approval gate.

##### Wave 1 (parallel)

**W1-1: Extract the shared stage template** — Weight: M, Gate: none, Deps: none.

- Move the current stages/jobs/steps into the v1 stage template, add typed
  `pythonVersion` and `cultures` parameters, and preserve safe environment
  mapping, ODBC provisioning, checkout paths, branch push, and PR creation.
- **Integration:** `.azure/azure-pipelines.semanticmodel-translations.yml`,
  `.azure/templates/semanticmodel-translations.v1.stage.yml`.

**W1-2: Define contract-first static tests** — Weight: S, Gate: none, Deps: none.

- Test the template and consumer as separate artifacts, including trigger
  ownership, repository alias, parameter defaults, secret boundaries, checkout
  semantics, Fabric CLI arguments, and PR flow.
- **Integration:** `tests/test_azure_pipeline.py`.

##### Wave 2

**W2-1: Add the minimal consumer example and operator guide** — Weight: M,
Gate: none, Deps: W1-1 and W1-2.

- Replace the monolithic sample with the distributable consumer, document
  same-project and cross-project resource names, authorization and Build
  Service permissions, runtime variables/variable groups, immutable ref
  pinning, branch customization, and a manual first-run check.
- Run the focused pipeline contract tests and the full repository test suite.
- **Integration:**
  `.azure/examples/azure-pipelines.semanticmodel-translations.yml`, `README.md`,
  `tests/test_azure_pipeline.py`.

##### Definition of done

- REQ-P0-001 through REQ-P0-005 pass static contract tests and the existing
  suite remains green.
- The consumer example has only trigger/configuration/template wiring; the
  translator-owned stage template contains all executable behavior.
- Documentation demonstrates both repository-resource forms and explicitly
  identifies the authorization and Build Service permissions needed to read
  the translator repository, push a branch, and create a PR in the consumer.
- Independent Azure DevOps execution is reported separately if credentials or
  a suitable organization are unavailable locally; the limitation must not be
  represented as live verification.

No GitHub issues are created for these work items because no installed GitHub
capability is available in this planning session; W1-1 through W2-1 are the
implementation records.

### Initiative: Property-aware description bindings

**Status:** implemented; local verification complete. **Started:** 2026-10-01.
**Goal:** Resolve `{{bind_description:bind_marker}}` from glossary description
columns, separately from caption translations for the same binding key.

Use a distinct keyed `bind_description` parser marker; the translator previously
resolved all properties against the caption dictionary. The user's
glossary has `description` and `descriptionSvSE`, so a shared key must carry
independent caption and description values. Dominant constraint: compatibility.

#### Goals and non-goals

- REQ-DESC-GOAL-001: Emit English and Swedish glossary descriptions for an
  explicitly bound object without changing its caption.
- REQ-DESC-GOAL-002: Configure existing database column names through the CLI
  and shared Azure stage template without database migration.
- REQ-DESC-GOAL-003: Preserve existing marker syntax, dictionary APIs, safe
  diagnostics, and bounded dictionary reads.
- REQ-DESC-NOGO-001: No implicit description marker: `{{bind:description}}`
  remains a caption binding whose key is literally `description`.
  Bare `{{bind_description}}` without a caption binding and empty
  `{{bind_description:}}` create no description binding.
- REQ-DESC-NOGO-002: No change to trigger policy, PR behavior, credentials, or
  required caption dictionary columns.
- REQ-DESC-NOGO-003: No schema migration or automatic querying of undeclared
  description columns.

#### Requirements and acceptance criteria

- REQ-DESC-P0-001: Support explicit description bindings using the same source
  key as captions. Acceptance: one key with different caption/description
  values emits the correct separate values in each culture; a description
  binding works when the object has no source description.
- REQ-DESC-P0-002: Preserve parser disambiguation. Acceptance: bare
  `{{bind:description}}` binds caption, explicit
  `{{bind_description:description}}` binds description, and an empty explicit
  key never becomes a valid description binding. Short `{{bind_description}}`
  paired with `{{bind:key}}` reuses the caption key, in either comment order.
  The property short form reuses an already attached caption binding on the
  same object. Bare short form without caption binding and superseded
  `{{bind:description:key}}` create no description binding.
- REQ-DESC-P0-003: Add optional Fabric description culture-column mappings
  usable with existing tall and wide caption schemas. Acceptance: explicit
  `en-US=description sv-SE=descriptionSvSE` reads these columns under the
  configured source/bind-marker key; omitted configuration issues the legacy
  query and requires no extra columns; NULL caption values cannot discard
  otherwise valid description values. Retain active filtering, identifier
  validation, parameterization, batch/row limits, and redacted failures.
- REQ-DESC-P0-004: Preserve caption lookup/add/provenance APIs and existing
  description bindings against ordinary legacy dictionaries when no dedicated
  description namespace is configured. Once dedicated descriptions are
  configured, a missing description must not accidentally resolve to a caption.
  Preserve existing source/built-in/dictionary-only fallback policies.
- REQ-DESC-P0-005: Make optional mapping reachable through environment-bound
  runtime variables in the shared pipeline, keep its defaults unchanged, and
  document database, CLI, and consumer configuration with literal markers.
- REQ-DESC-P1-001: Support explicit description culture headers in CSV using
  one documented unambiguous convention; retain `description` metadata meaning
  unless a clearly documented explicit mapping opts in to translation.

#### Architectural decisions

- DEC-DESC-001: Use distinct `{{bind_description:key}}` markers with a required
  non-empty explicit key, or `{{bind_description}}` with an attached caption key.
  Resolve pending short comments when the object is created, in either order.
  Keep ordinary `{{bind:key}}` caption semantics, including
  literal key `description`. Remove the uncommitted superseded description
  syntax. Addresses REQ-DESC-P0-001/002.
- DEC-DESC-002: Add a property-specific description dictionary namespace with
  independent conflicts/provenance while retaining caption methods and fields.
  Description lookup prefers this namespace; legacy caption lookup remains the
  compatibility path only when dedicated descriptions are not configured.
  Addresses REQ-DESC-P0-001/004.
- DEC-DESC-003: Expose an optional culture-to-column mapping rather than hard
  coding `descriptionSvSE`. `en-US=description` explicitly identifies the base
  description's language. CLI: `--fabric-description-columns`; pipeline:
  optional `fabricDescriptionColumns`. Select configured columns in both Fabric
  schema modes, keyed by the existing source column; include description-only rows.
  Addresses REQ-DESC-P0-003/005.

#### Implementation and verification

**Wave 1 — implemented; local verification complete:** one implementer, one
worktree. Total items: 1; critical path: 1 wave; max width: 1; Gate: none;
Deps: none; Weight: L.

**W1-DESC-1: Add description values end to end.** Extend dictionary storage and
lookup, Fabric config/query/ingestion, CLI mappings, translator resolution,
optional stage-template runtime wiring, and operator docs. Add targeted
regressions for syntax ambiguity, separate property values/conflicts, NULL
caption rows, legacy lookup, missing dedicated translations, safe provider
errors, and pipeline optionality. Run the complete suite and independently
demonstrate generated cultures from one bound object and two description
languages. **Integration:** `src/pbi_translator/{dictionary,fabric_dictionary,
cli,translator,parser}.py`, `.azure/templates/semanticmodel-translations.v1.stage.yml`,
`README.md`, relevant dictionary/parser/translator/CLI/pipeline tests.

**Definition of done:** REQ-DESC-P0-001 through REQ-DESC-P0-005 have executable
regression coverage and an independent CLI demonstration. Actual Fabric/Azure
execution requires existing authorized connectivity and must be reported
separately from local provider-contract verification.

**Worktree:** `.worktrees/description-bindings`, branch
`feature/description-bindings`; implementation follows this amendment there.
GitHub issue creation is unavailable: `gh auth status` reports an invalid token.
W1-DESC-1 records this authorized work without delaying implementation.

**Decision log (append-only):**

| Date | ID | Decision |
| --- | --- | --- |
| 2026-10-01 | DEC-DESC-001 | User revised syntax to bind_description with explicit key or short form reusing the attached caption key. |
| 2026-10-01 | DEC-DESC-002 | Separate description namespace with legacy compatibility. |
| 2026-10-01 | DEC-DESC-003 | Optional explicit culture-column mappings in both Fabric schema modes. |

## Completed Initiatives

None recorded yet.


## Initiative: Strict explicit translation bindings (2026-10-22)

**Original intent:** Fix silent binding loss; do not support historical markers;
document only valid markers; fail generation when an explicit binding is unresolved.
**Problem evidence:** User observed that an unsupported description directive cleared
a valid pending caption binding. Parser currently drops pending markers, and translator
currently falls back when explicit dictionary lookup fails.
**Complexity:** Tier 2; contained parser/translator/generation/docs change.

### Goals and non-goals
- REQ-STRICT-GOAL-001: Every explicit binding either translates or yields an actionable error.
- REQ-STRICT-GOAL-002: Invalid directives identify their source location.
- REQ-STRICT-GOAL-003: Failed generation leaves output and artifacts untouched.
- REQ-STRICT-NOGO-001: No historical marker compatibility; user explicitly excluded it.
- REQ-STRICT-NOGO-002: No change to technical-name defaults; separate concern.
- REQ-STRICT-NOGO-003: No stricter dictionary requirements for unbound objects.

### Requirements (P0)
- REQ-STRICT-P0-001: Reject malformed/unsupported bind-like directives and dangling,
  misplaced, or unresolved short description directives instead of discarding them.
  Acceptance: parser error includes file and line; valid current syntax remains accepted.
- REQ-STRICT-P0-002: For every explicitly bound property and requested culture, require
  a nonblank dictionary result. Missing key, missing culture/property, NULL/empty value,
  or absent dictionary fails even when source text or existing output is available.
  Acceptance: error identifies object, property, key, and culture; no fallback masks it.
- REQ-STRICT-P0-003: Validate before any generated file, coverage report, backup, or other
  output write, including dry-run and preserved-existing modes.
  Acceptance: multi-culture failure leaves all existing files unchanged and creates none.
- REQ-STRICT-P0-004: README documents current supported caption, display-folder and
  description forms, attachment rules, and strict failure behavior without historical syntax.
  Acceptance: examples match parser behavior and contain no superseded marker examples.

### Phase: Implement and verify strict binding generation
**Status:** completed
**Decision IDs:** DEC-STRICT-001, DEC-STRICT-002
**Requirements:** REQ-STRICT-P0-001 through REQ-STRICT-P0-004
**Issues:** Unavailable: `gh auth status` reports an invalid GitHub token; use the scoped
implementation task below without blocking authorized local work.
**Definition of Done:** All four P0 acceptance criteria have regression coverage;
full pytest suite passes; independent CLI demonstration shows valid translations and
nonzero failures with unchanged output for malformed/unresolved bindings.

### Planned Decisions
- DEC-STRICT-001: Recognize bind-intended syntax and validate attachment explicitly in
  the parser, using TmdlInputError with source location. Keep current explicit/short
  description syntax. Reject rather than reinterpret unsupported directives. Addresses:
  REQ-STRICT-P0-001/004.
- DEC-STRICT-002: Require property-specific lookup success for explicit bindings across
  all requested cultures before commit; source/existing translations never waive this
  requirement. Preserve current unbound fallback and description dictionary namespace
  behavior. Addresses: REQ-STRICT-P0-002/003.

**Research gate:** External research skipped: repository code defines this internal
marker language and existing generation planning already separates planning from writes;
no technology selection or unfamiliar domain decision is needed.
**Implementation task:** Extend parser validation, strict dictionary-bound translation
validation and CLI error handling as required; update README; add parser, translator and
CLI regression tests; run full tests and independent CLI evidence.
**Worktree:** `.worktrees/strict-bindings`, branch `fix/strict-bindings`. README and plan
start from main's current working copies to preserve existing uncommitted documentation.

### Decision Log
- DEC-STRICT-001: Implemented source-located rejection of invalid, misplaced,
  dangling and conflicting directives. Addresses REQ-STRICT-P0-001/004.
- DEC-STRICT-002: Implemented exact property-key resolution for every requested
  culture before generation writes. Addresses REQ-STRICT-P0-002/003.
- Verification: independent live CLI verified valid en-US/sv-SE output and
  invalid/missing binding failures in normal and dry-run modes, with unchanged
  output trees; 316 pytest tests passed. All four P0s satisfied; no scope drift.
- Integration authorized by user on 2026-10-22: merge latest fixes into main.


## Initiative: Minimal caption quoting (2026-10-23)

**Original intent:** Captions are always double quoted; Fabric removes unnecessary
quotes during sync and causes recurring diffs. User explicitly authorized changes
on main and instructed that no worktrees be used for this task.
**Problem evidence:** `emitter._props` and `pipeline._render_node` force
caption quoting, while `tmdl.encode_value` already selects necessary quoting and
`decode_value` accepts both supported forms. Fabric behavior is user-reported;
this change does not claim external Fabric format validation.
**Goals:** Emit simple captions without quotes; preserve escaping and required
quotes for complex captions; make reruns against normalized output stable.
**Non-goals:** No binding semantics changes, no new TMDL grammar, no default
translation-policy changes, and no unrelated normalization.

### Phase: Emit captions with necessary quoting only
**Status:** completed
**Decision IDs:** DEC-CAPTION-001
**Requirements:** REQ-CAPTION-P0-001, REQ-CAPTION-P0-002
**Issues:** Local authorized task; existing GitHub authentication is unavailable.
**Definition of Done:**
- REQ-CAPTION-P0-001: Both fresh emission and merge rendering delegate caption
  serialization to existing `encode_value` defaults; simple captions are unquoted
  and values requiring escaping/quoting retain their exact decoded meaning.
- REQ-CAPTION-P0-002: Regression tests exercise actual CLI generation and rerun
  with `--replace-existing` against Fabric-style unquoted simple captions; rerun
  reports unchanged output. Complex captions retain quotes. Relevant tests and
  full suite pass, and independent verification presents CLI evidence.

### Planned Decisions
- DEC-CAPTION-001: Remove caption-specific `always_quote` from emitter and merge
  renderer, reusing the established common encoder rather than adding formatting
  heuristics or postprocessing. Both paths must agree to prevent rerun diffs.
  Addresses: REQ-CAPTION-P0-001, REQ-CAPTION-P0-002.

**Research gate:** External research skipped: this is a narrow internal serializer
change, supported by local encoder/decoder behavior and the user's sync evidence;
no external specification assertion or technology choice is required.
**Implementation task:** Update both renderers; revise affected golden assertions
and fixtures only as needed; add meaningful quoting and real CLI stability
regressions; run full suite and independent verification.
**Branch strategy:** Work directly on main per the user's explicit override;
preserve existing uncommitted changes. No commit or merge is authorized here.

### Decision Log
<!-- Record completion after independent verification. -->


### Amendment: Microsoft TMDL canonical compliance (2026-10-23)

**Scope extension authorized by user:** Validate generated output against Microsoft
recommended TMDL. Official `Microsoft.AnalysisServices` 19.118.3 harness evidence:
`tmp/microsoft-tmdl-validation/verification-report.md`, `boundary-output.txt`, and
original/generated versus reserialized artifacts. These results supersede the
previous assumption that all existing encoder quoting rules should remain.

**DEC-CAPTION-002:** Match observed official text serialization: quote values only
for leading/trailing whitespace or when both first and last characters are double
quotes (including the one-double-quote value). Emit colons, internal quotes, and
unmatched edge quotes raw. Decode quoted wrappers only when both boundaries match;
accept those valid raw forms, including in source properties (remove the parser's
starts-with-quote-only rejection). Escape wrapped double quotes correctly. Reject
CR/LF in text properties before any writes: the existing literal-newline encoding
fails official parsing. Validate exact decoded TOM values at boundary cases.

**DEC-CAPTION-003:** Fresh output uses canonical `cultureInfo`; continue accepting
both header forms and preserving the existing header during merge. Match official
layout: no interior blank lines, exactly two terminal newlines, and omit empty TOM
translations. Apply these rules consistently to emission and merge rendering.

**Additional acceptance (REQ-CAPTION-P0-003):** Update regression expectations and
README to reflect supported one-line values and canonical output. Demonstrate
actual official serialization → CLI rerun → official serialization with no diff,
and assert exact TOM values for colon, internal/boundary quotes, whitespace, empty
values, and rejected CR/LF; full suite passes. Investigate any remaining serializer
normalization using harness evidence before declaring sync stability.
**Research:** Official SDK execution and Microsoft documentation already supplied
by the parent/tester provide sufficient primary evidence; no further research
needed. Continue on main, preserving user edits; no worktrees or commits.


### Completion evidence: Minimal caption quoting (2026-10-23)

- DEC-CAPTION-001: Both rendering paths use common minimal-value encoding;
  caption-specific forced quoting removed.
- DEC-CAPTION-002: Official boundary quoting/decoding rules implemented; exact
  TOM values verified and CR/LF rejected before writes.
- DEC-CAPTION-003: Fresh canonical cultureInfo header, preserved existing accepted
  headers, canonical spacing/endings, and empty-translation omission verified.
- Independent official SDK 19.118.3 verification: PASS. Fresh en-US/sv-SE output
  byte-identical to official serialization; 16 TOM translations across all object
  kinds and nine boundary captions exact. Official → CLI preserve/replace/dry-diff
  → official leaves bytes and semantics unchanged. Empty header has zero
  translations and exact output. Four LF/CR normal/dry failures exit 6 without
  output mutations. Evidence: `tmp/microsoft-tmdl-validation/verification-report.md`.
- Full Python suite: 356 passed in 2.58s. Cached Ruff 0.9.5: all checks passed.
  Mypy/Bandit unavailable; Fabric service not called. REQ-CAPTION-P0-001 through
  REQ-CAPTION-P0-003 satisfied under the independent official SDK verification.

## Initiative: Explicit display-folder translation (2026-11-11)

**Intent:** Translate a display folder only when its object has an explicit folder binding. A same-named caption dictionary entry must not translate an unbound folder.
**Issue tracking:** Unavailable; `gh auth status` reports an invalid GitHub token.
**Status:** implementation in progress.

### Requirements and implementation
- Add `{{bind_display_folder:KEY}}` for object comments and property markers. Retain the existing `{{bind:displayFolder:KEY}}` syntax as an equivalent supported alias. Conflicting or invalid markers follow existing strict binding rules.
- Omit unbound display-folder translations for all cultures and modes, including built-in Swedish and dictionary lookups. Explicitly bound folders require a nonblank dictionary value for every requested culture, as with other bindings.
- Update documentation and regression tests, including the reported caption/folder collision, the new marker forms, strict failures, dictionary-only mode, existing syntax, and culture-file output. Document that existing translation-preservation merge modes may preserve earlier folder translations.
- Run the relevant tests and full suite; demonstrate actual generated output for bound and unbound folders.
