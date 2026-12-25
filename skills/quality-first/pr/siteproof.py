"""Trusted observer wrapper: correlate typed arguments and returns, never report raw values."""
import ast
from difflib import SequenceMatcher
import dis
import inspect
import io
import json
from pathlib import Path
import runpy
import sys


def scalar(value):
    if type(value) not in (type(None), bool, int, float, str):
        raise ValueError('unsupported value')
    return type(value), value


def witness(calls, request, record):
    # Only unambiguous direct, scalar outputs. A warm-up, extra call, missing
    # action, unrelated helper or unsupported adapter cannot stand in for a test.
    if len(calls) != len(request['steps']) or len(calls) != len(record['events']):
        return []
    found = []
    for (line, name, args, value, lines), step, event in zip(calls, request['steps'], record['events']):
        if args is None:
            return []
        inputs = step['input']
        # Same-name inputs must match by name. Legacy adapters with wholly
        # different names are positional; a partial name overlap is ambiguous.
        if set(args) == set(inputs):
            supplied = [inputs[k] for k in args]
        elif args.keys() & inputs.keys():
            return []
        else:
            supplied = list(inputs.values())
        if list(map(scalar, args.values())) != list(map(scalar, supplied)):
            return []
        matches = [[ch, key] for ch, cells in event['observed'].items()
                   for key, observed in cells.items() if scalar(observed) == scalar(value)]
        found.append([line, name, matches, lines])
    return found


class LimitedBuffer(io.StringIO):
    def write(self, text):
        if len(text) + self.tell() > 1_048_576:
            raise ValueError('observation too large')
        return super().write(text)


def _arguments(frame):
    code, local = frame.f_code, frame.f_locals
    count = code.co_argcount + code.co_kwonlyargcount
    # Positional and keyword extensions follow all fixed slots. Check them
    # now: the function may clear or rebind the containers before returning.
    end = count + bool(code.co_flags & inspect.CO_VARARGS) + bool(code.co_flags & inspect.CO_VARKEYWORDS)
    if any(local[k] for k in code.co_varnames[count:end]):
        return None
    return {k: local[k] for k in code.co_varnames[:count]}


def _positions(code, offsets):
    # A source line alone cannot distinguish a condition from its body. Keep
    # only locations of executed instructions, never operand values or names.
    for item in dis.get_instructions(code):
        if item.offset in offsets and item.positions and None not in item.positions:
            start, end, col, last = item.positions
            if (start, col) < (end, last):
                yield start, col, end, last


def observe():
    runner = sys.argv[1]
    sys.argv = [runner]
    raw = sys.stdin.buffer.read()
    request = json.loads(raw)
    entry = str(Path(request['root'], request['entry']))
    sys.stdin = io.TextIOWrapper(io.BytesIO(raw), encoding='utf8')
    output = LimitedBuffer()
    calls = []
    pending = {}

    def capture(frame, event, value):
        code = frame.f_code
        if code.co_filename != entry or code.co_name == '<module>':
            return None
        if event == 'call':
            frame.f_trace_opcodes = True
            pending[frame] = _arguments(frame), set(), set()
        elif event == 'line' and frame in pending:
            # CPython 3.13 can reset this flag after the initial call event.
            frame.f_trace_opcodes = True
            pending[frame][1].add(frame.f_lineno)
        elif event == 'opcode' and frame in pending:
            pending[frame][2].add(frame.f_lasti)
        elif event == 'exception':
            pending.pop(frame, None)
        elif event == 'return' and len(calls) < 49:
            args, lines, offsets = pending.pop(frame, (None, set(), set()))
            evidence = sorted(lines) + sorted(set(_positions(code, offsets)))
            calls.append((code.co_firstlineno, code.co_qualname, args, value, evidence))
        return capture

    original, sys.stdout = sys.stdout, output
    # In 3.12 at least one live frame must request opcode events before
    # settrace registers the hook. This wrapper itself has no local trace.
    sys._getframe().f_trace_opcodes = True
    sys.settrace(capture)
    try:
        runpy.run_path(runner, run_name='__main__')
    finally:
        active = sys.gettrace() is capture
        sys.settrace(None)
        sys.stdout = original
    data = output.getvalue()
    try:
        proofs = witness(calls, request, json.loads(data)) if active and not pending else []
    except (TypeError, KeyError, ValueError, AttributeError):
        proofs = []
    # Preserve original JSON, including duplicate fields, for the strict parent reader.
    print(json.dumps(proofs))
    print(data, end='')


def _span(node):
    return node.lineno, node.col_offset, node.end_lineno, node.end_col_offset


def _branches(node):
    # Track independently skippable expressions even inside larger expressions.
    for part in ast.walk(node):
        if isinstance(part, ast.IfExp):
            yield part.body
            yield part.orelse
        elif isinstance(part, ast.BoolOp):
            yield from part.values


def _traceable(focus):
    # Direct-frame positions cannot certify deferred bodies, each comparison
    # in a chain or arbitrary compound headers (e.g. match patterns/guards).
    # If/while headers already have their tests isolated from their suites.
    if isinstance(focus, ast.stmt) and not isinstance(focus, (ast.Return, ast.Assign, ast.AugAssign, ast.Expr)):
        return False
    for part in ast.walk(focus):
        if isinstance(part, (ast.Lambda, ast.comprehension, ast.Yield, ast.YieldFrom, ast.Await)):
            return False
        if isinstance(part, ast.Compare) and len(part.ops) > 1:
            return False
    return True


def changed(site, before, after):
    # Align within this definition, not at absolute file offsets. Exclude unchanged
    # returns displaced by a preceding insertion. Ambiguous deletions need review.
    def statements(raw, span):
        if not span:
            return []
        tree = ast.parse(raw)
        rows = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.stmt) or not span[0] <= node.lineno <= span[1]:
                continue
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            focus = node.test if isinstance(node, (ast.If, ast.While)) else node
            rows.append((node, focus, ast.dump(focus)))
        return sorted(rows, key=lambda row: _span(row[0]))

    old = statements(before, site['oldRange'])
    new = statements(after, site['range'])
    if len(old) * len(new) > 1_000_000:
        return set()
    required = set()
    matcher = SequenceMatcher(None, [r[2] for r in old], [r[2] for r in new], autojunk=False)
    for op, left, right, start, stop in matcher.get_opcodes():
        if op == 'delete':
            return set()
        if op == 'equal':
            continue
        if any(not _traceable(row[1]) for row in old[left:right] + new[start:stop]):
            return set()
        for offset, (stmt, focus, _) in enumerate(new[start:stop]):
            required.add(stmt.lineno)
            required.add(_span(focus))
            # Only discount unchanged alternatives when the statements and
            # branch structure can be paired. Inserted alternatives need proof.
            prior = []
            if right - left == stop - start:
                prior = list(_branches(old[left + offset][1]))
            branches = list(_branches(focus))
            for index, branch in enumerate(branches):
                if len(prior) != len(branches) or ast.dump(branch) != ast.dump(prior[index]):
                    required.add(_span(branch))
    return required


def _covered(required, evidence, mutation):
    lines = {p for p in evidence if isinstance(p, int)}
    positions = [tuple(p) for p in evidence if isinstance(p, (list, tuple)) and len(p) == 4]
    for target in required:
        if isinstance(target, int):
            if target not in lines:
                return False
        elif mutation is not None and target[0] == mutation:
            # The injected fault replaces this return's expression; its original
            # columns apply only to candidate/repeat, not the synthetic operand.
            if not any(p[:2] >= target[:2] and p[0] == mutation for p in positions):
                return False
        elif not any(target[:2] <= p[:2] and p[2:] <= target[2:] for p in positions):
            return False
    return bool(required)


def supports(site, step, invocation, phase, fault):
    if not invocation or site['kind'] != 'definition' or fault['path'] != site['path']:
        return False
    bounds = site['oldRange'] if phase == 'fault' and fault['op'] == 'baseline' else site['range']
    if not bounds or invocation[:2] != [bounds[0], site['symbol']]:
        return False
    if 'fault' not in step:
        expected = [(ch, k) for ch, cells in step['expect'].items() for k in cells]
        return len(expected) == 1 and list(expected[0]) in invocation[2]
    if phase != 'fault' or fault['op'] != 'baseline':
        mutation = fault.get('line') if phase == 'fault' else None
        if not _covered(site['changed'], invocation[3], mutation):
            return False
    if 'line' in fault and fault['line'] not in site['changed']:
        return False
    fields = {(channel, key) for channel, values in step.get('fault', {}).items() for key in values}
    return len(fields) == 1 and fields.issubset(map(tuple, invocation[2]))


if __name__ == '__main__':
    observe()
