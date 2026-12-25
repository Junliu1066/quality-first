// The input is a JSON array of byte slices, never filenames or build targets.
package main

import (
	"encoding/json"
	"go/ast"
	"go/parser"
	"go/token"
	"os"
	"reflect"
	"sort"
	"strconv"
	"strings"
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
	Decisions                  []decision
	Dynamic                    int
}

type decision struct {
	Shape, Scope string
	Line         int
}

// A similarity hint, not boolean equivalence: short-circuit order and grouping
// may differ. Only compare simple predicates over fields of one object.
type guard struct {
	base   string
	fields map[string]bool
	terms  []string
}

func (g *guard) operand(expr ast.Expr) string {
	switch e := expr.(type) {
	case *ast.BasicLit:
		if e.Kind == token.INT {
			return e.Value
		}
	case *ast.SelectorExpr:
		id, ok := e.X.(*ast.Ident)
		if ok && (g.base == "" || g.base == id.Name) {
			g.base = id.Name
			g.fields[e.Sel.Name] = true
			return "." + e.Sel.Name
		}
	}
	return ""
}

func (g *guard) collect(expr ast.Expr, depth int) bool {
	if depth > 16 || len(g.terms) >= 24 {
		return false
	}
	switch e := expr.(type) {
	case *ast.ParenExpr:
		return g.collect(e.X, depth+1)
	case *ast.BinaryExpr:
		if e.Op == token.LAND || e.Op == token.LOR {
			g.terms = append(g.terms, e.Op.String())
			return g.collect(e.X, depth+1) && g.collect(e.Y, depth+1)
		}
		a, b := g.operand(e.X), g.operand(e.Y)
		switch e.Op {
		case token.EQL, token.NEQ, token.LSS, token.GTR, token.LEQ, token.GEQ:
		default:
			return false
		}
		if a == "" || b == "" {
			return false
		}
		if (e.Op == token.EQL || e.Op == token.NEQ) && a > b {
			a, b = b, a
		}
		g.terms = append(g.terms, a+e.Op.String()+b)
	default:
		prefix := ""
		if u, ok := expr.(*ast.UnaryExpr); ok && u.Op == token.NOT {
			prefix, expr = "!", u.X
		}
		call, ok := expr.(*ast.CallExpr)
		if !ok || len(call.Args) != 1 || call.Ellipsis.IsValid() {
			return false
		}
		fn, ok := call.Fun.(*ast.Ident)
		arg := g.operand(call.Args[0])
		if !ok || arg == "" {
			return false
		}
		g.terms = append(g.terms, prefix+fn.Name+"("+arg+")")
	}
	return true
}

func (out *facts) condition(expr ast.Expr, scope string, line int) {
	if scope == "" || expr.End()-expr.Pos() > 1024 {
		return
	}
	g := guard{fields: make(map[string]bool)}
	// Three predicates (plus two connectives) avoid routine nil and error checks.
	if g.collect(expr, 0) && len(g.terms) >= 5 && len(g.fields) >= 2 {
		sort.Strings(g.terms)
		out.Decisions = append(out.Decisions, decision{strings.Join(g.terms, " "), scope, line})
	}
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
		expr = ast.Unparen(expr)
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
			case *ast.IfStmt:
				out.condition(n.Cond, scope, line(n))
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
