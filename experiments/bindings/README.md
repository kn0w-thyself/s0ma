# What a third binding needs

This standalone Go probe checks the boundary between authored declarations
and compiler evidence. It uses the standard library with Go 1.21 or newer.

```sh
cd experiments/bindings/go
go test main.go main_test.go
echo '[{"id":"shop::Pay","body":"func Pay() int { return Fee() }"},{"id":"shop::Fee","body":"func Fee() int { return 1 }"}]' | go run main.go
```

The checker resolves the call to `shop::Fee` by symbol. Shadow it with a
local binding and the edge disappears. Invalid bodies report positions
relative to their body and produce no edges. This works without executing
the bodies, installing packages or adding Go to the s0ma toolchain.

A binding can share component IDs, behavioral fields, line attribution and
edge semantics. It needs its own syntax checks, package resolution and
evidence for each relation. Go's package scope differs from Node module
scope. A runtime would also need explicit handling of initialization,
returned errors, deferred calls and goroutines. A returned error is
insufficient evidence for a RAISES edge.

This experiment accepts one package of functions and types. It cannot
build, run, register a project or select Go in a s0ma manifest.

## Contract for a candidate binding

| Boundary | Common input and output | What the binding must establish |
| --- | --- | --- |
| Discovery | One ProjectTarget per root | Valid language, runtime, input roots and output ownership |
| Body parsing | BodyBinding.extract, validate and validate_example | Canonical body text, structural margin, source positions and supported declaration shapes |
| Resolution | Component IDs, declared imports, ModuleEvidence and DerivedEdge | Symbol identity after aliases and shadowing, type versus value use and the origin of each edge |
| Compilation | Modules, build inventory and source maps | Type checking, artifacts and source attribution without executing the application |
| Runtime | Registration records and watcher contracts | Load order, export identity, type-only records, observation boundaries and failure handling |
| Verification | Static build digest and selected host receipt | Reproduce the build without executing it. Bind any runtime claim to that build and executable |

The executable adapter shared today is the parser's BodyBinding. The resolver
also accepts symbol evidence. Compilation and host startup still have separate
implementations. This table specifies the evidence a future binding needs
before it can share those steps. It does not register a new plugin API.

For an acceptance test, keep a behavior fixed and change the implementation
language. Compare IDs, contracts, graph edges and bounded outcomes. Next,
mutate the implementation without touching its signature or metadata.
The outcome check must fail even if the other comparisons still pass.
