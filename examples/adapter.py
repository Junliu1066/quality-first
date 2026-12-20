"""Synthetic shop only. Imports the candidate; not for untrusted code."""
import ast
import json
from pathlib import Path
import sys
from types import SimpleNamespace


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


def counted(method):
    def mutate(self, *args, **kwargs):
        self.writes += 1
        return method(self, *args, **kwargs)
    return mutate


class ObservedEntries(list):
    # A compensating pop can hide an extra write from a final balance check.
    writes = 0
    append = counted(list.append)
    extend = counted(list.extend)
    insert = counted(list.insert)
    pop = counted(list.pop)
    remove = counted(list.remove)
    clear = counted(list.clear)
    reverse = counted(list.reverse)
    sort = counted(list.sort)
    __setitem__ = counted(list.__setitem__)
    __delitem__ = counted(list.__delitem__)
    __iadd__ = counted(list.__iadd__)
    __imul__ = counted(list.__imul__)


def snapshot(store):
    entries = store._entries
    return id(entries), getattr(entries, 'writes', None), tuple((type(v), v) for v in entries)


def rejects_without_write(operation, store, n):
    before = snapshot(store)
    try:
        operation(n)
    except ValueError:
        return snapshot(store) == before
    return False


def saves_once(service, store):
    entries = store._entries
    expected = []
    for quantity, cents in ((1, 100), (12, 1200)):
        before = getattr(entries, 'writes', None)
        saved_count = service.save(quantity)
        expected.append(cents)
        if store._entries is not entries or before is None or entries.writes != before + 1:
            return False
        if type(saved_count) is not int or saved_count != len(expected):
            return False
        if store._entries != expected or any(type(value) is not int for value in store._entries):
            return False
    return True


def preview_read_only(ui, store):
    before = snapshot(store)
    view = SimpleNamespace(total=None)
    ui.render(view, 2)
    if type(view.total) is not int or view.total != 200 or snapshot(store) != before:
        return False
    ui.click(view)
    return type(view.total) is int and view.total == 0 and snapshot(store) == before


def run(group, root):
    if group == 'lint':
        return lint(root)
    sys.path.insert(0, str(root))
    import store
    store._entries = ObservedEntries(store._entries)
    import service

    def correct(n):
        before = snapshot(store)
        actual = service.total(n)
        return type(actual) is int and actual == n * 100 and snapshot(store) == before

    if group == 'business':
        return {'unit-price': all(correct(n) for n in range(201)),
                'twelve-items': correct(12), 'ninety-nine-items': correct(99),
                'large-quantity': all(correct(n) for n in (655, 656, 657)),
                'exact-cents': correct(2**53 + 1),
                'save-once': saves_once(service, store)}
    if group == 'regression':
        import ui
        # An empty store cannot expose a preview or rejection that deletes prior orders.
        store._entries.append(700)
        return {'zero-int': correct(0),
                'reject-boolean': all(rejects_without_write(operation, store, n)
                                      for operation in (service.total, service.save) for n in (True, False)),
                'reject-negative': rejects_without_write(service.total, store, -1),
                'rejected-save-no-write': rejects_without_write(service.save, store, -1),
                'preview-read-only': preview_read_only(ui, store),
                'adjacent-orders': all(correct(n) for n in (11, 13, 98, 100))}
    raise ValueError(group)


if __name__ == '__main__':
    print(json.dumps(run(sys.argv[1], Path(sys.argv[2]))))
