# Master Plan

This is the living record of product initiatives for `pbi-translator`.

## Active Initiatives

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

## Completed Initiatives

None recorded yet.
