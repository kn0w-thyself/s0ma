# ganglion

This page is generated. Every line below is read from s0ma itself when the documentation is built, so editing it here would be undone by the next build — the place to make a change is the thing being described.

## In short

A declared watcher: it observes named parts of the system and judges what it sees against what it expected.

## What it is

A ganglion is a part whose job is to watch other parts. It names which ones it observes — individually, or by a pattern covering a whole file or a whole layer — states what it expects normal behaviour to look like, says what should happen when what it sees does not match, and says what it must never do while it watches. It is the part of a s0ma system that forms judgements about the rest of it.

## Why it exists

It is how a system notices its own trouble instead of waiting to be told about it. Because the watching relationship is declared, anyone can ask which parts of a system are watched, by what, and against which expectation — a question no ordinary monitoring setup can answer from the code.

## When to use it

Use a ganglion when something has to assess behaviour rather than produce it: timing and promise-keeping at a single part, patterns across a file, or judgements that span the whole system.

## When not to use it

Do not use a ganglion to do the work it is watching; a watcher that also acts is two parts wearing one name. Do not use one to confirm a fixed expected result either. That is a verification, which runs on demand and either passes or fails. s0ma calls a `FUNCTION_BOUNDARY` ganglion at each call of a part it observes, and it judges that one call. When it names the part in `watches:`, an optional line that only a `FUNCTION_BOUNDARY` ganglion may carry, a breach fails the call; for a part it only observes, a breach is logged as a warning and the call goes on. A `SUBSYSTEM` or `SYSTEM` ganglion is written for a batch of calls, and s0ma does not call it.

## How it is written

```text
ganglion <name> :: <LAYER>
    visibility: <PUBLIC | INTERNAL | TEST>
    intent: "<what this evaluator assesses>"
    observes: [<part names or patterns>]
    scope: <FUNCTION_BOUNDARY | SUBSYSTEM | SYSTEM>
    priors: "<what normal is expected to look like>"
    on_anomaly: "<what to do when it is not>"
    forbids: "<what it must never do while it watches>"
    watches: [<nerves whose prohibition it holds>]
    ---
    def <name>(signal: Signal) -> EvaluationResult:
        <body>
```

## Related ideas

- contrasts-with [test](test.md)
- part-of [.s0ma file](s0ma-file.md)
- requires [intent](intent.md)
- requires [layer](layer.md)
- requires [visibility](visibility.md)

## Worked examples

- none recorded

## What decides this

- `authority:spec/ganglion-declaration`

## Where to read the decision

- `packages/s0ma-dsl/docs/s0ma-dsl-spec-v0.17.0.md#4.3`

## Where to look next

- [Glossary](glossary.md)
- [Anatomy of a .s0ma file](anatomy-of-a-s0ma-file.md)
- [Every kind of declaration, line by line](../reference/quick-reference-readable.md)
- [Every concept, in one table](../reference/concepts-index.md)
- [Everything s0ma can do](../reference/surfaces-index.md)
- [Every command, and what it takes](../reference/cli.md)
- [Every setting a project can declare](../reference/configuration.md)
- [Every report s0ma can make](../reference/diagnostics.md)
- [What s0ma answers an agent with](../reference/mcp.md)
- [What the viewer shows you](../reference/studi0.md)
- [Backing a contract line with a check](../guides/backing-a-contract-line.md)
- [Building an app with s0ma over MCP — walkthrough](../walkthrough.md)
- [Your first module: the anatomy of a .s0ma file](../guides/first-module.md)

---

## Identity

- Topic id: `concept:ganglion`
- Release: `0.25.0 (preview)`
- Documentation snapshot: `sha256:91010ff9646afbd9`
