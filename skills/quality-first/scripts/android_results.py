"""Strict AndroidJUnitRunner text protocol and one terminal UI snapshot."""
import re
from xml.etree import ElementTree

from boundary import require


def instrumentation(raw, cases):
    lines = raw.replace('\r\n', '\n').rstrip('\n').split('\n')
    if not any(line.startswith('INSTRUMENTATION_STATUS: ') for line in lines):
        raise ValueError('EMPTY')
    require(lines.pop() == 'INSTRUMENTATION_CODE: -1')
    fields, results = {}, {}
    running = None
    continuation = False
    for i, line in enumerate(lines):
        if line.startswith('INSTRUMENTATION_RESULT: stream='):
            break
        if line.startswith('INSTRUMENTATION_STATUS: '):
            key, sep, value = line.removeprefix('INSTRUMENTATION_STATUS: ').partition('=')
            require(sep and key not in fields)
            fields[key] = value
            continuation = key in ('stream', 'stack')
        elif line.startswith('INSTRUMENTATION_STATUS_CODE: '):
            code = line.split(': ', 1)[1]
            require(fields.keys() in ({'class', 'test', 'current', 'numtests', 'id', 'stream'},
                                      {'class', 'test', 'current', 'numtests', 'id', 'stream', 'stack'}))
            require(fields['id'] == 'AndroidJUnitRunner' and fields['numtests'] == str(len(cases)))
            require(fields['current'] == str(len(results) + 1))
            case = fields['class'] + '#' + fields['test']
            require(case in cases and case not in results)
            if code == '1':
                require(running is None and 'stack' not in fields)
                require(fields['stream'] in ('', '\n' + fields['class'] + ':'))
                running = case
            else:
                require(running == case and code in ('0', '-1', '-2', '-3', '-4'))
                if code == '0':
                    require('stack' not in fields and fields['stream'] == '.')
                    results[case] = 'PASS'
                else:
                    results[case] = 'FAIL' if code in ('-1', '-2') else 'SKIP'
                running = None
            fields.clear()
            continuation = False
        else:
            require(continuation and not line.startswith('INSTRUMENTATION_'))
            fields[next(reversed(fields))] += '\n' + line
    else:
        raise ValueError('INCOMPLETE')
    require(not fields and running is None and len(results) == len(cases) and results.keys() == set(cases))
    summary = '\n'.join(lines[i:]).removeprefix('INSTRUMENTATION_RESULT: stream=').strip()
    require(summary and 'INSTRUMENTATION_' not in summary)
    if set(results.values()) == {'PASS'}:
        noun = 'test' if len(cases) == 1 else 'tests'
        require(re.fullmatch(rf'Time: [0-9.,]+\s+OK \({len(cases)} {noun}\)', summary))
    return results


def _explicitly_hidden(node):
    hidden = False
    for key in ('visible-to-user', 'visibleToUser', 'visible', 'displayed', 'hidden'):
        value = node.get(key)
        if value is not None:
            require(value in ('true', 'false'))
            hidden |= value == ('true' if key == 'hidden' else 'false')
    visibility = node.get('visibility')
    if visibility is not None:
        require(visibility in ('visible', 'invisible', 'gone', '0', '4', '8'))
        hidden |= visibility not in ('visible', '0')
    bounds = node.get('bounds')
    if bounds is None:
        return hidden
    point = r'\[(-?[0-9]{1,10}),(-?[0-9]{1,10})\]'
    match = re.fullmatch(point + point, bounds)
    require(match is not None)
    coords = tuple(map(int, match.groups()))
    require(all(-2**31 <= coord < 2**31 for coord in coords))
    left, top, right, bottom = coords
    require(left <= right and top <= bottom)
    return hidden or left == right or top == bottom


def controls(xml, package, expected):
    require('<!' not in xml and expected)
    try:
        tree = ElementTree.fromstring(xml)
    except ElementTree.ParseError as exc:
        raise ValueError('INVALID_UI') from exc
    require(tree.tag == 'hierarchy' and len(tree) == 1 and tree[0].get('package') == package)
    observed = {}
    parents = {child: parent for parent in tree.iter() for child in parent}
    checked = set()
    hidden = False
    for node in tree.iter('node'):
        if node.get('package') != package:
            continue
        key = node.get('resource-id', '').removeprefix(package + ':id/')
        if key in expected and node.get('resource-id') == package + ':id/' + key:
            require(key not in observed)
            observed[key] = node.get('text')
            # Check only matched paths; hidden IDs still count towards uniqueness.
            current = node
            while current is not None and current not in checked:
                hidden |= _explicitly_hidden(current)
                checked.add(current)
                current = parents.get(current)
    return not hidden and observed == expected
