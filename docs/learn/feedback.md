# feedback

This page is generated. Every line below is read from s0ma itself when the documentation is built, so editing it here would be undone by the next build — the place to make a change is the thing being described.

## In short

A report to the people who make s0ma, shown to you in full and sent only after you approve that exact report.

## What it is

Feedback is the path for telling the people who make s0ma what happened: a report prepared on your own machine, shown to you whole, and sent only after you have approved that exact report. Preparation is local and needs no network, and sending needs nothing set up: the first time you approve a report, s0ma asks the s0ma team's feedback service for this machine's token, which carries nothing about you, the machine or a project. The feedback data is redacted by a fixed rule and limited to an agreed list of context, so no transcripts, prompts, source, raw logs, or hardware identifiers travel by default. What you approved is what is transmitted, what is stored, and what the receipt refers back to.

## Why it exists

Sending anything from a developer's machine is a trust decision, and the only honest way to ask for it is to show the whole feedback report first and let the person say no. Building it this way also keeps it harmless: nothing about preparing or sending a feedback report can change what a build, a check, or a running system does.

## When to use it

Use the feedback path when something about s0ma itself is worth reporting — a diagnostic that confused you, a step that failed, a guide that misled you — and expect to read the report before it goes.

## When not to use it

Do not describe a feedback report as anonymous; it is pseudonymous and locally redacted, which is a different and more honest claim. Do not treat feedback as background collection either — nothing is gathered while you work, and nothing leaves the machine without a person approving that exact report.

## Related ideas

- part-of [s0ma](s0ma.md)

## Worked examples

- none recorded

## What decides this

- `authority:prd/FR-FB-1`
- `authority:prd/FR-FB-11`
- `authority:prd/FR-FB-2`
- `authority:prd/FR-FB-3`
- `authority:prd/FR-FB-8`
- `authority:prd/NFR-6`

## Where to read the decision

- `references/s0ma-prd.md#7.7 Feedback (FR-FB) **[NEW v1.9]**`
- `references/s0ma-prd.md#8. Non-functional requirements (NFR)`

## Where to look next

- [Glossary](glossary.md)
- [Every kind of declaration, line by line](../reference/quick-reference-readable.md)
- [Every concept, in one table](../reference/concepts-index.md)
- [Everything s0ma can do](../reference/surfaces-index.md)
- [Every command, and what it takes](../reference/cli.md)
- [Every setting a project can declare](../reference/configuration.md)
- [Every report s0ma can make](../reference/diagnostics.md)
- [What s0ma answers an agent with](../reference/mcp.md)
- [What the viewer shows you](../reference/studi0.md)
- [Removing s0ma](../uninstall.md)
- [Seeing your system, and telling the s0ma team what you found](../guides/studi0-feedback.md)
- [What s0ma trusts](../trust-model.md)

---

## Identity

- Topic id: `concept:feedback`
- Release: `0.25.0 (preview)`
- Documentation snapshot: `sha256:809a958d8915d8ad`
