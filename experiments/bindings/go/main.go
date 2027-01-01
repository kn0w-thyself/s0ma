// Command main is an offline feasibility probe for a third implementation
// language. It is not a production language binding.
//
// It reads a JSON array of {"id": "module::Name", "body": "..."} records from
// stdin, type-checks the bodies as one virtual Go package and writes a JSON
// report. Exit status is 0 for a clean report, 1 for a report with diagnostics
// and 2 for malformed input, which produces no report.
//
// Limits:
//   - Bodies are parsed and type-checked, never compiled, linked or executed.
//     A clean report says nothing about runtime behavior.
//   - Each body holds exactly one function or type. Imports, methods, and
//     package-level const, var and init declarations are refused.
//   - All modules share one package scope, so two modules cannot declare the
//     same name. Module boundaries and visibility are not modelled.
//   - CALLS edges cover direct calls to declared functions. Calls through
//     function values, interfaces or fields produce no edge. Calls inside a
//     closure belong to the enclosing component.
//   - Edges are withheld when there is any diagnostic, because partial symbol
//     information could be misleading.
//   - Shape and syntax problems stop the probe before type checking.
//   - Columns count bytes. Diagnostic wording comes from the Go toolchain and
//     may differ between Go releases.
package main

import (
	"cmp"
	"encoding/json"
	"errors"
	"fmt"
	"go/ast"
	"go/parser"
	"go/scanner"
	"go/token"
	"go/types"
	"io"
	"os"
	"slices"
	"strings"
)

// prefix turns a body into a Go file. Its length is subtracted from offsets
// so that diagnostics stay relative to the body.
const prefix = "package probe\n"

type record struct {
	ID   string `json:"id"`
	Body string `json:"body"`
}

type edge struct {
	From string `json:"from"`
	To   string `json:"to"`
	Kind string `json:"kind"`
}

type diagnostic struct {
	Component string `json:"component"`
	Line      int    `json:"line"`
	Column    int    `json:"column"`
	Message   string `json:"message"`
}

type report struct {
	Components  []string     `json:"components"`
	Edges       []edge       `json:"edges"`
	Diagnostics []diagnostic `json:"diagnostics"`
}

func main() {
	clean, err := run(os.Stdin, os.Stdout)
	if err != nil {
		fmt.Fprintln(os.Stderr, "probe:", err)
		os.Exit(2)
	}
	if !clean {
		os.Exit(1)
	}
}

// run reads records, writes the report and says whether it is clean.
func run(in io.Reader, out io.Writer) (bool, error) {
	records, err := readRecords(in)
	if err != nil {
		return false, err
	}
	result := analyze(records)
	encoder := json.NewEncoder(out)
	encoder.SetEscapeHTML(false)
	encoder.SetIndent("", "  ")
	return len(result.Diagnostics) == 0, encoder.Encode(result)
}

// readRecords returns validated records sorted by ID, which makes the report
// independent of input order.
func readRecords(in io.Reader) ([]record, error) {
	decoder := json.NewDecoder(in)
	decoder.DisallowUnknownFields()
	var records []record
	if err := decoder.Decode(&records); err != nil {
		return nil, fmt.Errorf("read records: %w", err)
	}
	if records == nil {
		return nil, errors.New("read records: expected an array")
	}
	if err := decoder.Decode(new(json.RawMessage)); err != io.EOF {
		return nil, errors.New("read records: unexpected data after the array")
	}

	if len(records) == 0 {
		return nil, errors.New("no components")
	}
	seen := map[string]bool{}
	for _, r := range records {
		module, name, _ := strings.Cut(r.ID, "::")
		if module == "" || !token.IsIdentifier(name) || name == "_" || types.Universe.Lookup(name) != nil {
			return nil, fmt.Errorf("invalid component id %q: want module::Name", r.ID)
		}
		if seen[r.ID] {
			return nil, fmt.Errorf("duplicate component id %q", r.ID)
		}
		seen[r.ID] = true
	}
	slices.SortFunc(records, func(a, b record) int { return cmp.Compare(a.ID, b.ID) })
	return records, nil
}

// analyze checks sorted records as one virtual package.
func analyze(records []record) report {
	result := report{Components: []string{}, Edges: []edge{}, Diagnostics: []diagnostic{}}
	bodies := map[string]string{}
	for _, r := range records {
		result.Components = append(result.Components, r.ID)
		bodies[r.ID] = r.Body
	}

	fset := token.NewFileSet()
	diagnose := func(id string, offset int, message string) {
		line, column := bodyPosition(bodies[id], offset)
		result.Diagnostics = append(result.Diagnostics, diagnostic{id, line, column, message})
	}
	// Raw file offsets are used throughout, so a //line comment in a body
	// cannot redirect a diagnostic. Files are named after their component.
	diagnoseAt := func(pos token.Pos, message string) {
		file := fset.File(pos)
		diagnose(file.Name(), file.Offset(pos), message)
	}

	files := make([]*ast.File, 0, len(records))
	for _, r := range records {
		file, err := parser.ParseFile(fset, r.ID, prefix+r.Body, parser.AllErrors|parser.SkipObjectResolution)
		if err != nil {
			var list scanner.ErrorList
			if !errors.As(err, &list) {
				diagnose(r.ID, 0, err.Error())
			}
			for _, problem := range list {
				diagnose(r.ID, problem.Pos.Offset, problem.Msg)
			}
			continue
		}
		checkShape(file, localName(r.ID), diagnoseAt)
		files = append(files, file)
	}

	if len(result.Diagnostics) == 0 && len(files) > 0 {
		info := &types.Info{Uses: map[*ast.Ident]types.Object{}}
		config := types.Config{
			GoVersion: "go1.22",
			Error: func(err error) {
				var problem types.Error
				if !errors.As(err, &problem) || !problem.Pos.IsValid() {
					diagnose(records[0].ID, 0, err.Error())
					return
				}
				// Tab-indented text is follow-up detail for an earlier error.
				// It can embed positions that are not relative to the body.
				if strings.HasPrefix(problem.Msg, "\t") {
					return
				}
				message, _, _ := strings.Cut(problem.Msg, "\n")
				diagnoseAt(problem.Pos, message)
			},
		}
		pkg, err := config.Check("probe", fset, files, info)
		if err != nil && len(result.Diagnostics) == 0 {
			diagnose(records[0].ID, 0, err.Error())
		}
		if err == nil {
			result.Edges = callEdges(records, files, pkg, info)
		}
	}

	slices.SortFunc(result.Diagnostics, func(a, b diagnostic) int {
		return cmp.Or(
			cmp.Compare(a.Component, b.Component),
			cmp.Compare(a.Line, b.Line),
			cmp.Compare(a.Column, b.Column),
			cmp.Compare(a.Message, b.Message),
		)
	})
	return result
}

// checkShape refuses everything except one function or type named want.
func checkShape(file *ast.File, want string, refuse func(token.Pos, string)) {
	var names []*ast.Ident
	refused := false
	reject := func(pos token.Pos, message string) {
		refused = true
		refuse(pos, message)
	}

	for _, decl := range file.Decls {
		switch d := decl.(type) {
		case *ast.FuncDecl:
			if d.Recv != nil {
				reject(d.Pos(), "methods are not supported")
				continue
			}
			if d.Body == nil {
				reject(d.Pos(), "function has no body")
			}
			names = append(names, d.Name)
		case *ast.GenDecl:
			switch d.Tok {
			case token.IMPORT:
				reject(d.Pos(), "imports are not allowed")
			case token.TYPE:
				for _, spec := range d.Specs {
					names = append(names, spec.(*ast.TypeSpec).Name)
				}
			default:
				reject(d.Pos(), "package-level "+d.Tok.String()+" declarations are not allowed")
			}
		}
	}

	for i, name := range names {
		switch {
		case name.Name == "init" || name.Name == "_":
			reject(name.Pos(), "declaration name "+name.Name+" is not allowed")
		case i > 0:
			reject(name.Pos(), "extra declaration "+name.Name)
		case name.Name != want:
			reject(name.Pos(), "declared name "+name.Name+" does not match component name "+want)
		}
	}
	if len(names) == 0 && !refused {
		reject(file.Package, "expected one function or type declaration")
	}
}

// callEdges matches callees by types.Object identity rather than spelling, so
// a parameter or local variable that shadows a component adds no edge.
func callEdges(records []record, files []*ast.File, pkg *types.Package, info *types.Info) []edge {
	owners := map[types.Object]string{}
	for _, r := range records {
		owners[pkg.Scope().Lookup(localName(r.ID))] = r.ID
	}

	found := map[edge]bool{}
	edges := []edge{}
	for i, file := range files {
		ast.Inspect(file, func(node ast.Node) bool {
			call, ok := node.(*ast.CallExpr)
			if !ok {
				return true
			}
			name := calleeName(call.Fun)
			if name == nil {
				return true
			}
			// Conversions such as Cents(1) resolve to a TypeName, not a Func.
			function, ok := info.Uses[name].(*types.Func)
			if !ok {
				return true
			}
			target, ok := owners[function]
			e := edge{From: records[i].ID, To: target, Kind: "CALLS"}
			if ok && !found[e] {
				found[e] = true
				edges = append(edges, e)
			}
			return true
		})
	}
	slices.SortFunc(edges, func(a, b edge) int {
		return cmp.Or(cmp.Compare(a.From, b.From), cmp.Compare(a.To, b.To))
	})
	return edges
}

// calleeName unwraps parentheses and explicit type arguments.
func calleeName(expr ast.Expr) *ast.Ident {
	for {
		switch e := expr.(type) {
		case *ast.Ident:
			return e
		case *ast.ParenExpr:
			expr = e.X
		case *ast.IndexExpr:
			expr = e.X
		case *ast.IndexListExpr:
			expr = e.X
		default:
			return nil
		}
	}
}

func localName(id string) string {
	_, name, _ := strings.Cut(id, "::")
	return name
}

// bodyPosition converts a file offset to a one-based line and byte column in
// the body. Offsets outside the body are clamped to its nearest end.
func bodyPosition(body string, offset int) (line, column int) {
	offset = min(max(offset-len(prefix), 0), len(body))
	before := body[:offset]
	return strings.Count(before, "\n") + 1, offset - strings.LastIndex(before, "\n")
}
