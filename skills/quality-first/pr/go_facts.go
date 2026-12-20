// The input is a JSON array of byte slices, never filenames or build targets.
package main

import (
	"encoding/json"
	"go/ast"
	"go/parser"
	"go/token"
	"os"
	"reflect"
	"strconv"
)

type access struct {
	Receiver, Name, Scope string
	Write                 bool
	Line                  int
}

type field struct {
	Owner, Name, Tag string
	Line             int
}

type facts struct {
	Package                    string
	Imports, Defs, Refs, Skips map[string]int
	Fields                     []field
	Access                     []access
	Dynamic                    int
}

func receiver(expr ast.Expr, depth int) string {
	if depth > 16 {
		return ""
	}
	switch e := expr.(type) {
	case *ast.Ident:
		return e.Name
	case *ast.StarExpr:
		return receiver(e.X, depth+1)
	case *ast.ParenExpr:
		return receiver(e.X, depth+1)
	case *ast.SelectorExpr:
		if base := receiver(e.X, depth+1); base != "" {
			return base + "." + e.Sel.Name
		}
	}
	return ""
}

func (out *facts) structFields(spec *ast.TypeSpec, line func(ast.Node) int) {
	s, ok := spec.Type.(*ast.StructType)
	if !ok {
		return
	}
	for _, f := range s.Fields.List {
		tag := ""
		if f.Tag != nil {
			raw, err := strconv.Unquote(f.Tag.Value)
			if err != nil {
				out.Dynamic = line(f)
				continue
			}
			tag = reflect.StructTag(raw).Get("json")
		}
		for _, id := range f.Names {
			if id.IsExported() {
				out.Fields = append(out.Fields, field{spec.Name.Name, id.Name, tag, line(id)})
			}
		}
	}
}

func parse(src []byte) *facts {
	set := token.NewFileSet()
	file, err := parser.ParseFile(set, "", src, 0)
	if err != nil {
		return nil
	}
	// Ignore candidate line directives when locating review evidence.
	line := func(n ast.Node) int { return set.PositionFor(n.Pos(), false).Line }
	out := &facts{
		Package: file.Name.Name,
		Imports: map[string]int{}, Defs: map[string]int{},
		Refs: map[string]int{}, Skips: map[string]int{},
	}
	for _, imp := range file.Imports {
		name, err := strconv.Unquote(imp.Path.Value)
		if err != nil {
			return nil
		}
		out.Imports[name] = line(imp)
	}
	for name, obj := range file.Scope.Objects {
		out.Defs[name] = set.PositionFor(obj.Pos(), false).Line
	}
	for _, ref := range file.Unresolved {
		if out.Refs[ref.Name] == 0 {
			out.Refs[ref.Name] = line(ref)
		}
	}
	writes := make(map[ast.Expr]bool)
	mark := func(expr ast.Expr) {
		if expr == nil {
			return
		}
		writes[expr] = true
		switch expr.(type) {
		case *ast.IndexExpr, *ast.StarExpr:
			out.Dynamic = line(expr)
		}
	}
	for _, decl := range file.Decls {
		scope := ""
		if fn, ok := decl.(*ast.FuncDecl); ok {
			scope = fn.Name.Name
			if fn.Recv != nil && len(fn.Recv.List) > 0 {
				out.Defs["."+scope] = line(fn.Name)
				scope = receiver(fn.Recv.List[0].Type, 0) + "." + scope
			}
		}
		ast.Inspect(decl, func(node ast.Node) bool {
			switch n := node.(type) {
			case *ast.TypeSpec:
				out.structFields(n, line)
			case *ast.AssignStmt:
				for _, lhs := range n.Lhs {
					mark(lhs)
				}
			case *ast.IncDecStmt:
				mark(n.X)
			case *ast.RangeStmt:
				mark(n.Key)
				mark(n.Value)
			case *ast.SelectorExpr:
				base := receiver(n.X, 0)
				if base == "" && writes[n] {
					out.Dynamic = line(n)
				}
				out.Access = append(out.Access, access{base, n.Sel.Name, scope, writes[n], line(n)})
			case *ast.CallExpr:
				if sel, ok := n.Fun.(*ast.SelectorExpr); ok {
					switch sel.Sel.Name {
					case "Skip", "Skipf", "SkipNow":
						out.Skips[scope] = line(n)
					case "FieldByName", "MethodByName":
						out.Dynamic = line(n)
					}
				}
			}
			return true
		})
	}
	return out
}

func main() {
	var sources [][]byte
	if err := json.NewDecoder(os.Stdin).Decode(&sources); err != nil {
		os.Exit(1)
	}
	results := make([]*facts, len(sources))
	for i, src := range sources {
		results[i] = parse(src)
	}
	if err := json.NewEncoder(os.Stdout).Encode(results); err != nil {
		os.Exit(1)
	}
}
