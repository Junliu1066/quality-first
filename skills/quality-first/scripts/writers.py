"""Locate syntactic Python writes and simple local aliases without importing the candidate."""
import ast
from collections import Counter
import hashlib
import json
import keyword
import sys


class Writes(ast.NodeVisitor):
    def __init__(self, field):
        self.field = field
        self.scope = []
        self.rows = []
        self.definitions = Counter()
        self.aliases = {}

    def record(self, node, receiver, kind):
        match = self.resolve(receiver)
        if match is False:
            return
        self.rows.append({'function': '.'.join(self.scope) or '<module>',
                          'line': node.lineno, 'kind': kind if match else 'dynamic'})

    def definition(self, node):
        # Decorators and defaults execute outside the declared function body.
        for key, value in ast.iter_fields(node):
            if key != 'body':
                for child in value if isinstance(value, list) else [value]:
                    if isinstance(child, ast.AST):
                        self.visit(child)
        self.local_body(node.name, node.body)
        self.aliases.pop(node.name, None)

    def local_body(self, name, body):
        outer = self.aliases
        self.aliases = {}
        self.scope.append(name)
        self.definitions['.'.join(self.scope)] += 1
        for statement in body:
            self.visit(statement)
        self.scope.pop()
        self.aliases = outer

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = definition

    def visit_Lambda(self, node):
        self.visit(node.args)
        self.local_body('<lambda>', [node.body])

    def comprehension(self, node):
        # AST lists the result before the generators that bind its names.
        outer = self.aliases
        self.aliases = outer.copy()
        for generator in node.generators:
            self.visit(generator.iter)
            self.visit(generator.target)
            for condition in generator.ifs:
                self.visit(condition)
        if isinstance(node, ast.DictComp):
            self.visit(node.key)
            self.visit(node.value)
        else:
            self.visit(node.elt)
        self.aliases = outer

    visit_ListComp = visit_SetComp = visit_DictComp = visit_GeneratorExp = comprehension

    def resolve(self, value):
        # True: receiver, False: unrelated, None: depends on the branch.
        if isinstance(value, ast.Name):
            return value.id == self.field[0] or self.aliases.get(value.id, False)
        if isinstance(value, ast.NamedExpr):
            return self.resolve(value.value)
        if isinstance(value, (ast.IfExp, ast.BoolOp)):
            # `and` and `or` return an operand, not necessarily a boolean.
            choices = value.values if isinstance(value, ast.BoolOp) else (value.body, value.orelse)
            states = {self.resolve(operand) for operand in choices}
            return states.pop() if len(states) == 1 else None
        return False

    def branches(self, paths, *, match_subject=False):
        before = self.aliases
        merged = None
        for path in paths:
            self.aliases = before.copy()
            for child in path:
                if isinstance(child, ast.match_case) and isinstance(child.pattern, ast.MatchAs):
                    # A top-level capture binds the already evaluated subject before the guard.
                    name = child.pattern.name
                    if name:
                        self.aliases[name] = match_subject
                self.visit(child)
            if merged is None:
                merged = self.aliases
                continue
            for name in merged.keys() | self.aliases.keys():
                if merged.get(name, False) != self.aliases.get(name, False):
                    merged[name] = None
        self.aliases = merged

    def visit_If(self, node):
        self.visit(node.test)
        self.branches((node.body, node.orelse))

    def visit_IfExp(self, node):
        self.visit(node.test)
        self.branches(([node.body], [node.orelse]))

    def visit_Match(self, node):
        self.visit(node.subject)
        # Keep a no-match path unless the last case is an unguarded catch-all.
        paths = [[case] for case in node.cases]
        last = node.cases[-1]
        if last.guard or not isinstance(last.pattern, ast.MatchAs) or last.pattern.pattern:
            paths.append([])
        self.branches(paths, match_subject=self.resolve(node.subject))

    def visit_BoolOp(self, node):
        self.visit(node.values[0])
        for value in node.values[1:]:
            self.branches(([], [value]))

    def visit_NamedExpr(self, node):
        self.assign([node.target], node.value)

    def assign(self, targets, value):
        self.visit(value)
        match = self.resolve(value)
        for target in targets:
            self.visit(target)
            if isinstance(target, ast.Name) and target.id != self.field[0] and match is not False:
                self.aliases[target.id] = match

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.aliases.pop(node.id, None)

    def visit_Assign(self, node):
        self.assign(node.targets, node.value)

    def visit_AnnAssign(self, node):
        if node.value is not None:
            self.assign([node.target], node.value)
            self.visit(node.annotation)

    def visit_Attribute(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)) and node.attr == self.field[1]:
            self.record(node, node.value, 'delete' if isinstance(node.ctx, ast.Del) else 'store')
        self.generic_visit(node)

    def visit_Call(self, node):
        if (isinstance(node.func, ast.Name) and node.func.id in ('setattr', 'delattr')
                and len(node.args) >= 2):
            key = node.args[1]
            if not isinstance(key, ast.Constant) or key.value == self.field[1]:
                kind = node.func.id if isinstance(key, ast.Constant) else 'dynamic'
                self.record(node, node.args[0], kind)
        self.generic_visit(node)


def scan(source, field, owner):
    parts = field.split('.')
    if len(parts) != 2 or not all(p.isidentifier() and not keyword.iskeyword(p)
                                  for p in parts + owner.split('.')):
        raise ValueError('expected receiver.attribute and qualified owner')
    visitor = Writes(tuple(parts))
    visitor.visit(ast.parse(source.decode('utf-8-sig')))
    owners = {row['function'] for row in visitor.rows if row['kind'] != 'dynamic'}
    ambiguous = any(row['kind'] == 'dynamic' for row in visitor.rows)
    if owners - {owner}:
        status = 'REVIEW'
    elif ambiguous or not owners or visitor.definitions[owner] != 1:
        status = 'UNVERIFIED'
    else:
        status = 'NO_MATCH'
    return {'scope': 'single-python-file-syntactic-writes', 'status': status,
            'subject': hashlib.sha256(source).hexdigest(), 'field': field, 'owner': owner,
            'locations': visitor.rows, 'unresolvedDynamic': ambiguous}


def main(args):
    try:
        if len(args) != 3:
            raise ValueError('expected FILE FIELD OWNER')
        with open(args[0], 'rb') as stream:
            source = stream.read(1_048_577)
        if len(source) > 1_048_576:
            raise ValueError('input too large')
        report = scan(source, args[1], args[2])
    except (OSError, ValueError, RecursionError, SyntaxError):
        report = {'status': 'UNVERIFIED', 'message': '请核对 UTF-8 源文件、字段和所有者'}
    print(json.dumps(report))
    return {'NO_MATCH': 0, 'REVIEW': 1, 'UNVERIFIED': 2}[report['status']]


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
