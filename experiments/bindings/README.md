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
