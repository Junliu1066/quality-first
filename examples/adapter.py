"""Synthetic shop only. Imports the candidate; not for untrusted code."""
import ast
import json
from pathlib import Path
import sys


def mutable_default(node):
    if isinstance(node, (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)):
        return True
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id in {'list', 'dict', 'set', 'bytearray'})


def lint(root):
    texts = [x.read_text(encoding='utf-8') for x in root.glob('*.py')]
    nodes = [node for text in texts for node in ast.walk(ast.parse(text))]
    defaults = [value for node in nodes if isinstance(node, ast.arguments)
                for value in node.defaults + node.kw_defaults]
    return {
        'no-bare-except': not any(isinstance(n, ast.ExceptHandler) and n.type is None for n in nodes),
        'no-mutable-default': not any(mutable_default(n) for n in defaults),
        'no-trailing-space': all(line.rstrip() == line for text in texts for line in text.splitlines()),
    }


def rejects(price, n):
    try:
        price(n)
    except ValueError:
        return True
    return False


def run(group, root):
    if group == 'lint':
        return lint(root)
    sys.path.insert(0, str(root))
    from service import total

    def correct(n):
        actual = total(n)
        return type(actual) is int and actual == n * 100

    if group == 'business':
        return {'unit-price': all(correct(n) for n in range(201)),
                'twelve-items': correct(12), 'ninety-nine-items': correct(99)}
    if group == 'regression':
        return {'zero-int': correct(0), 'reject-boolean': rejects(total, True) and rejects(total, False),
                'reject-negative': rejects(total, -1),
                'adjacent-orders': all(correct(n) for n in (11, 13, 98, 100))}
    raise ValueError(group)


if __name__ == '__main__':
    print(json.dumps(run(sys.argv[1], Path(sys.argv[2]))))
