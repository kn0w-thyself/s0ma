# ADR-019: Implementation languages

**Status:** Accepted by the owner on 2026-12-31.

## Decision

Behavioral declarations, component identities and relationships belong to one
language. Each project selects one implementation binding. Preserve Python as
the default. Admit TypeScript targeting Node ES modules experimentally under
[§4.13](../../packages/s0ma-dsl/docs/s0ma-dsl-spec-v0.17.0.md#413-project-configuration)
and [R13](../contracts/0.14.0-schema-and-surface-budget.md#21-revision-r13--implementation-binding-budget-2026-12-31).

Language-specific parsing, symbol analysis, diagnostics, emission and startup
must supply evidence to the common model. The compiler owns declaration
semantics. Each runtime remains usable without the compiler or a model
service. Pin the feasibility environment to Node 22.20.0 and TypeScript
7.1.2 for reproducible tests. These pins establish no support floor.

## Why one target per project

A second independent DSL would duplicate resolution, governance and tooling.
Selecting a host per file would also require a transport and a contract for
cross-host calls, errors, values and concurrency. Separate projects can
represent such boundaries explicitly with integrations today.

## Acceptance

1. Compare shop contracts, component identities, edges, coverage and inspection
   answers with each build's own digests. Compare normalized registry records
   and bounded pricing outcomes. An unchanged interface can conceal a changed result.
2. A refund guard must refuse missing, denied or mismatched approval before any
   payment attempt. A caller's claim supplies no authority. Test a bypass against
   a rejecting fake provider. Under ADR-016 through ADR-018 a watched violation
   remains primary with the provider failure as cause. Await async parts before
   dispatch, isolate concurrent calls and suppress nested watcher dispatch.
   Exercise the two verification switches independently and together.
3. Separate static declarations, startup checks, loaded watchers and observed
   outcomes. Type-check examples and run them explicitly in isolation. Never
   include live observations in deterministic build output.
4. Static commands may invoke trusted offline analyzers, never application
   code, install scripts, project plugins or automatic downloads. A managed
   host validates the inventory before importing production modules in
   dependency order and verifies registration and export identity before use.

## Rollout

Keep legacy Python readers and fixtures. Fail closed on unsupported capabilities
and target changes, including writes into a foreign build. Readers must opt in
to new major versions. Require installed, offline and native platform evidence
before a release. Package ownership, compatibility ranges, publication and
any mixed-language runtime remain separate decisions.
