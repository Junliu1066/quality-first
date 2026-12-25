"""Bounded lexical hints for named JS test callbacks; never a parse or a pass."""
import re


_LEXEME = re.compile(r'''\s+|//[^\r\n]*|/\*.*?\*/|'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|'''
                    r'''`(?:\\.|[^`\\])*`|[\w$]+|=>|.''', re.S)
_PAIRS = {'(': ')', '[': ']', '{': '}'}


def _tokens(data):
    if len(data) > 1_048_576:
        return None
    words, lines, ends, stack = [], [], {}, []
    line = 1
    for match in _LEXEME.finditer(data.decode('utf-8-sig', 'replace')):
        word = match.group()
        if not word.isspace() and not word.startswith(('//', '/*')):
            index = len(words)
            if index >= 100_000:
                return None
            if word in _PAIRS:
                stack.append(index)
            elif word in _PAIRS.values():
                if not stack or _PAIRS[words[stack[-1]]] != word:
                    return None
                start = stack.pop()
                ends[start] = index
                ends[index] = start
            words.append(word)
            lines.append(line)
        line += word.count('\n')
    if stack:
        return None
    return words, lines, ends


def _body(words, lines, ends, start, stop):
    checks, returns = [], []
    i = start
    while i < stop:
        word = words[i]
        # A nested callback's return does not exit the test.
        if word == '{' and words[i - 1] == ')':
            before = ends[i - 1] - 1
            if words[before] not in ('if', 'for', 'while', 'switch', 'catch', 'with'):
                i = ends[i] + 1
                continue
        if word == '{' and words[i - 1] == '=>':
            i = ends[i] + 1
            continue
        if word == 'return' and words[i - 1] != '.':
            returns.append(i)
        if word in ('assert', 'expect'):
            cursor = i + 1
            while cursor < stop and words[cursor] == '.':
                cursor += 2
            if cursor < stop and words[cursor] == '(':
                checks.append(i)
        i += 1
    early = []
    if checks:
        # `return assert(...)` still runs the assertion; `return\nassert(...)` does not.
        last = checks[-1]
        boundary = max((i for i in range(start, last) if words[i] in (';', '}')), default=-1)
        separate = lines[last] > lines[last - 1] and (
            words[last - 1] in (')', ']') or words[last - 1].isalnum()
            and words[last - 1] not in ('await', 'void'))
        early = [lines[i] for i in returns if i < last and
                 (i < boundary or lines[i + 1] > lines[i] or separate)]
    return len(checks), early


def _cases(data):
    parsed = _tokens(data)
    if parsed is None:
        return None
    words, lines, ends = parsed
    cases = {}
    i = 0
    while i + 4 < len(words):
        if (words[i] not in ('test', 'it') or words[i + 1] != '('
                or words[i + 2][0] not in "'\"`" or words[i + 3] != ','):
            i += 1
            continue
        name, end = words[i + 2][1:-1], ends[i + 1]
        if name in cases:
            return None
        start = i + 4
        if words[start] == '{':  # Node options before the callback
            start = ends[start] + 2
        while start < end and words[start] not in ('{', '=>'):
            start += 1
        if start < end:
            start += int(words[start] == '=>')
            checks, early = _body(words, lines, ends, start + int(words[start] == '{'), end)
            cases[name] = (lines[i], checks, early)
        i = end + 1
    return cases


def delta(before, after):
    old, new = _cases(before), _cases(after)
    if old is None or new is None:
        return
    for name, (line, count, early) in old.items():
        current, remaining, exits = new.get(name, (line, 0, []))
        if remaining < count:
            yield dict(level='gap', code='ASSERTION_REMOVED', line=current,
                       detail='具名测试中的常见断言减少，需核对迁移或替代证据')
        if count and len(exits) > len(early):
            yield dict(level='gap', code='TEST_EARLY_RETURN', line=exits[0],
                       detail='测试在断言之前新增返回路径，需核对实际触发情况')
