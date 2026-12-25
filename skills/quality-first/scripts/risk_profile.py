"""Select advisory counterexamples by task; a model label can never change a gate."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boundary import require
from practice_catalog import document

LIBRARY = Path(__file__).resolve().parents[1] / 'references/learning/risks.json'
TASKS = {'gateway': ('M01', 'M15', 'M14'), 'alerts': ('M13', 'M12', 'M10'),
         'migration': ('M17', 'M13', 'M09'), 'design': ('M04', 'M02', 'M03'),
         'edit': ('M06', 'M05', 'M08'), 'contract': ('M20', 'M07', 'M11'),
         'merge': ('M16', 'M10', 'M09'), 'performance': ('M19', 'M14', 'M15'),
         'reference': ('M18', 'M11', 'M13')}


def shortlist(catalog, task, model='', host=''):
    topics = list(TASKS[task])
    references, prioritize = [], []
    for version, environment, area, risk, grade, source in catalog['profiles']:
        require(risk in TASKS[area] and grade in ('E0', 'E1', 'E2', 'E3', 'E4'))
        url = catalog['sources'][source]
        if area != task or version != model or not host or environment != host or host == 'unspecified':
            continue
        references.append(dict(id=risk, level=grade, source=url))
        if grade in ('E3', 'E4'):
            prioritize.append(risk)
    topics.sort(key=lambda r: r not in prioritize)
    return dict(revision=catalog['revision'], advisory=True, authorized=False,
                scope='exact' if references else 'generic', sources=references,
                cards=[dict(id=key, **dict(zip(catalog['fields'], catalog['risks'][key], strict=True)))
                       for key in topics])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('task', choices=TASKS)
    parser.add_argument('--model', default='')
    parser.add_argument('--host', default='')
    args = parser.parse_args()
    try:
        print(json.dumps(shortlist(document(LIBRARY), args.task, args.model, args.host), ensure_ascii=False))
    except (OSError, KeyError, ValueError, TypeError, RecursionError):
        sys.exit('资料不完整；按实际业务复核，不推断模型倾向。')
