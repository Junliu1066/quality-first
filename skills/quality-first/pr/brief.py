"""Read-only projections of the finalized, already redacted review."""
from collections import defaultdict
import hashlib
import json

from navigation import guide_for, index


LEVELS = ('block', 'stale', 'gap', 'warn')


def _groups(result, guides):
    groups = defaultdict(list)
    for row in result['findings']:
        groups[row['level'], row['domain'], row['code']].append(row)
    for level, domain, code in sorted(groups, key=lambda k: (LEVELS.index(k[0]), k[1], k[2])):
        identity = json.dumps([result.get('subject'), level, domain, code]).encode()
        group_id = hashlib.sha256(identity).hexdigest()[:24]
        rows = sorted(groups[level, domain, code], key=lambda r: (
            r.get('path', ''), r.get('line') or 0, json.dumps(r, sort_keys=True)))
        group = dict(id=group_id, level=level, domain=domain, code=code, count=len(rows))
        if guide := guide_for(domain, code, guides):
            group['guide'] = guide
        yield group, rows


def summarize(result, detail=None):
    fields = ('release', 'build', 'version', 'subject', 'status', 'assessment', 'counts', 'changedCount', 'affectedCount')
    view = {k: result.get(k) for k in fields}
    view.update(groups=[], omitted=len(result['findings']), authorized=False, complete=False)
    if detail and (result['counts'].get('stale') or not result.get('subject')):
        view['error'] = 'DETAIL_UNAVAILABLE'
        return view
    guides = index()
    if not detail and result.get('quality'):
        view['quality'] = [dict(code=row['code'], guide=row['guide']) for row in result['quality'][:3]
                           if guides.get(('codes', row['code'])) == row['guide']]
    for i, (group, rows) in enumerate(_groups(result, guides)):
        if detail:
            if group['id'] == detail:
                view.update(groups=[group], items=rows, omitted=view['omitted'] - len(rows))
                return view
            continue
        if i < 3:
            group['example'] = rows[0]
            view['omitted'] -= 1
        view['groups'].append(group)
    if detail:
        view['error'] = 'UNKNOWN_GROUP'
    return view
