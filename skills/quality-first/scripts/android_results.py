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


def controls(xml, package, expected):
    require('<!' not in xml and expected)
    try:
        tree = ElementTree.fromstring(xml)
    except ElementTree.ParseError as exc:
        raise ValueError('INVALID_UI') from exc
    require(tree.tag == 'hierarchy' and len(tree) == 1 and tree[0].get('package') == package)
    observed = {}
    for node in tree.iter('node'):
        if node.get('package') != package:
            continue
        key = node.get('resource-id', '').removeprefix(package + ':id/')
        if key in expected and node.get('resource-id') == package + ':id/' + key:
            require(key not in observed)
            observed[key] = node.get('text')
    return observed == expected
