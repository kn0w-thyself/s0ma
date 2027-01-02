package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"slices"
	"strings"
	"testing"
)

var shop = []record{
	{"prices::Product", "type Product struct {\n\tSKU string\n\tUnitPriceCents int\n}"},
	{"prices::Price", `func Price(product Product, quantity int) int {
	if quantity < 1 {
		panic("quantity must be at least 1")
	}
	return product.UnitPriceCents * quantity
}`},
	{"orders::Total", `func Total(product Product) int {
	return Price(product, 1) + (Price)(product, 2)
}`},
}

// probe runs records through the JSON boundary and returns the raw output too.
func probe(t *testing.T, records []record) (report, string) {
	t.Helper()
	input, err := json.Marshal(records)
	if err != nil {
		t.Fatal(err)
	}
	var output bytes.Buffer
	clean, err := run(bytes.NewReader(input), &output)
	if err != nil {
		t.Fatal(err)
	}
	var result report
	if err := json.Unmarshal(output.Bytes(), &result); err != nil {
		t.Fatal(err)
	}
	if clean != (len(result.Diagnostics) == 0) {
		t.Fatalf("clean = %v with diagnostics %v", clean, result.Diagnostics)
	}
	return result, output.String()
}

func TestCorrectShop(t *testing.T) {
	got, output := probe(t, shop)
	want := report{
		Components:  []string{"orders::Total", "prices::Price", "prices::Product"},
		Edges:       []edge{{"orders::Total", "prices::Price", "CALLS"}},
		Diagnostics: []diagnostic{},
	}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("got %+v, want %+v", got, want)
	}

	reversed := slices.Clone(shop)
	slices.Reverse(reversed)
	if _, again := probe(t, reversed); again != output {
		t.Fatalf("output depends on input order:\n%s\n%s", output, again)
	}
}

func TestDiagnosticsAreBodyRelative(t *testing.T) {
	tests := []struct {
		name, body   string
		line, column int
	}{
		{"wrong return type", "func Price() int {\n\treturn \"free\"\n}", 2, 9},
		{"first line", "func Price() int { return missing }", 1, 27},
		{"line directive", "func Price() int {\n//line fake.go:90\n\treturn missing\n}", 3, 9},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			got, _ := probe(t, []record{{"prices::Price", test.body}})
			if len(got.Diagnostics) != 1 {
				t.Fatalf("got diagnostics %+v, want one", got.Diagnostics)
			}
			d := got.Diagnostics[0]
			if d.Component != "prices::Price" || d.Line != test.line || d.Column != test.column || d.Message == "" {
				t.Fatalf("got %+v, want line %d column %d", d, test.line, test.column)
			}
		})
	}
}

func TestWrongCallerWithholdsEdges(t *testing.T) {
	records := slices.Clone(shop)
	records[2].Body = "func Total(product Product) int {\n\treturn Price(product, \"two\")\n}"
	got, _ := probe(t, records)
	if len(got.Edges) != 0 || len(got.Diagnostics) != 1 {
		t.Fatalf("got %+v, want one diagnostic and no edges", got)
	}
	if d := got.Diagnostics[0]; d.Component != "orders::Total" || d.Line != 2 {
		t.Fatalf("got %+v, want orders::Total line 2", d)
	}
}

func TestShadowingUsesSymbolIdentity(t *testing.T) {
	got, _ := probe(t, []record{
		{"prices::Price", "func Price(n int) int { return n }"},
		{"orders::Parameter", "func Parameter(Price func(int) int) int { return Price(1) }"},
		{"orders::Local", `func Local() int {
	Price := func(n int) int { return n }
	return Price(1)
}`},
		{"orders::Mixed", `func Mixed() int {
	first := Price(1)
	Price := func(n int) int { return n }
	return first + Price(2)
}`},
	})
	want := []edge{{"orders::Mixed", "prices::Price", "CALLS"}}
	if len(got.Diagnostics) != 0 || !reflect.DeepEqual(got.Edges, want) {
		t.Fatalf("got %+v, want edges %+v", got, want)
	}
}

func TestBodiesAreNotExecuted(t *testing.T) {
	got, _ := probe(t, []record{
		{"effects::Explode", `func Explode() { panic("executed") }`},
		{"effects::Spin", "func Spin() { Explode(); for {} }"},
	})
	if len(got.Diagnostics) != 0 || len(got.Edges) != 1 {
		t.Fatalf("got %+v, want one edge and no diagnostics", got)
	}

	sentinel := filepath.Join(t.TempDir(), "executed")
	body := fmt.Sprintf("import \"os\"\nfunc Touch() { os.WriteFile(%q, nil, 0o600) }", sentinel)
	got, _ = probe(t, []record{{"effects::Touch", body}})
	if len(got.Diagnostics) != 1 || !strings.Contains(got.Diagnostics[0].Message, "imports") {
		t.Fatalf("got %+v, want the import refused", got.Diagnostics)
	}
	if _, err := os.Stat(sentinel); !os.IsNotExist(err) {
		t.Fatalf("sentinel file should not exist: %v", err)
	}
}

func TestRefusedShapes(t *testing.T) {
	tests := map[string]string{
		"empty":             "",
		"syntax":            "func Price( {",
		"extra function":    "func Price() {}\nfunc Other() {}",
		"extra type":        "type (\n\tPrice int\n\tOther int\n)",
		"var initializer":   "var Price = func() int { panic(1) }()",
		"extra initializer": "func Price() {}\nvar hidden = 1",
		"init":              "func Price() {}\nfunc init() {}",
		"method":            "func (p int) Price() {}",
		"missing body":      "func Price()",
		"wrong name":        "func Cost() {}",
	}
	for name, body := range tests {
		t.Run(name, func(t *testing.T) {
			got, _ := probe(t, []record{{"prices::Price", body}})
			if len(got.Diagnostics) == 0 || len(got.Edges) != 0 {
				t.Fatalf("got %+v, want a refusal", got)
			}
		})
	}
}

func TestMalformedInput(t *testing.T) {
	for _, input := range []string{
		`null`,
		`[]`,
		`[{"id":"shop::int","body":"type int string"}]`,
		`[] []`,
		`[{"id":"Price","body":""}]`,
		`[{"id":"a::B","body":"","extra":1}]`,
		`[{"id":"a::B","body":""},{"id":"a::B","body":""}]`,
	} {
		var output bytes.Buffer
		if _, err := run(strings.NewReader(input), &output); err == nil || output.Len() != 0 {
			t.Errorf("input %s: err = %v, output = %q", input, err, output.String())
		}
	}
}
