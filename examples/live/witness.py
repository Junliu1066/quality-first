"""Rebuild measurements from the server's journal and Chrome's own trace, not adapter output."""
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'skills/quality-first/scripts'))
from boundary import require, unique  # noqa: E402


def original(data):
    return json.loads(data, object_pairs_hook=unique)


def reconstruct(req):
    root = Path(req['files']['backend']).parent
    side = req['side']
    session = os.environ['QF_SESSION']
    sources = {name: {case: {} for case in req['cases']} for name in req['channels']}
    journal = (root / (side + '.jsonl')).read_bytes().splitlines()
    events = {}
    for line in journal:
        entry = original(line)
        case, step = entry['view'], entry['action']
        require(entry['session'] == session and (case, step) not in events)
        events[case, step] = entry
        for name in ('storage', 'response'):
            if name in sources:
                for field, value in entry[name].items():
                    sources[name][case][step + '.' + field] = value
    if 'visible' in sources:
        raw = original((root / (side + '.browser')).read_bytes())
        require(raw['browser'] and raw['session'] == session)
        for case, steps in raw['pages'].items():
            for row in steps:
                step = row['step']
                event = events.pop((case, step))
                require(original(row['request']) == {'action': step, 'view': case})
                require(original(row['body']) == event['response'])
                for field, value in row['visible'].items():
                    if step == 'unplanned' and field == 'target' and value != '无计划':
                        value = 'missing-label'
                    elif value in (None, '', '无计划'):
                        value = None
                    else:
                        value = int(value)
                    sources['visible'][case][step + '.' + field] = value
        require(not events)
    return dict(run=req['run'], versions=req['versions'], side=side, session=session,
                environment='host' if side == 'backend' else 'browser', sources=sources)


if __name__ == '__main__':
    print(json.dumps(reconstruct(original(sys.stdin.buffer.read())), sort_keys=True))
