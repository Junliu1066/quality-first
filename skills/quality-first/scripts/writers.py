"""Locate direct Python attribute stores, never import the candidate or infer aliases."""
import ast
import hashlib
import json
import keyword
import sys


class Writes(ast.NodeVisitor):
    def __init__(self, field):
        self.field = field
        self.scope = []
        self.rows = []

    def record(self, node, kind):
        self.rows.append({'function': '.'.join(self.scope) or '<module>',
                          'line': node.lineno, 'kind': kind})

    def definition(self, node):
        # Decorators and defaults execute outside the declared function body.
        for key, value in ast.iter_fields(node):
            if key != 'body':
                for child in value if isinstance(value, list) else [value]:
                    if isinstance(child, ast.AST):
                        self.visit(child)
        self.scope.append(node.name)
        for statement in node.body:
            self.visit(statement)
        self.scope.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = definition

    def visit_Lambda(self, node):
        self.visit(node.args)
        self.scope.append('<lambda>')
        self.visit(node.body)
        self.scope.pop()

    def visit_AnnAssign(self, node):
        if node.value is not None:
            self.generic_visit(node)

    def visit_Attribute(self, node):
        if (isinstance(node.ctx, (ast.Store, ast.Del)) and isinstance(node.value, ast.Name)
                and (node.value.id, node.attr) == self.field):
            self.record(node, 'delete' if isinstance(node.ctx, ast.Del) else 'store')
        self.generic_visit(node)

    def visit_Call(self, node):
        if (isinstance(node.func, ast.Name) and node.func.id in ('setattr', 'delattr')
                and len(node.args) >= 2 and isinstance(node.args[0], ast.Name)
                and node.args[0].id == self.field[0]):
            key = node.args[1]
            if not isinstance(key, ast.Constant) or key.value == self.field[1]:
                self.record(node, 'dynamic' if not isinstance(key, ast.Constant) else node.func.id)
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
    status = 'REVIEW' if owners - {owner} else 'UNVERIFIED' if ambiguous or not owners else 'NO_MATCH'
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
