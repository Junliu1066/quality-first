"""Track individual assertions separately from whole-suite status."""
from memory_store import append, rows


def observe(db, module, report, harness):
    previous = {r['topic']: r for r in rows(db, module) if r['kind'] == 'test'}
    changes = []
    for group, result in report['groups'].items():
        for case in result['tested']:
            topic = group + ':' + case
            old = previous.pop(topic, None)
            if case in result['failed']:
                state = 'REOPENED' if old and old['state'] == 'RETESTED' else 'FAILED'
                if old and old['state'] == 'REOPENED':
                    state = 'REOPENED'
            elif not old:
                state = 'SEEN'
            elif old['state'] in ('SEEN', 'RETESTED') or old['harness'] != harness or old['subject'] == report['subject']:
                continue
            else:
                # One assertion recovered, not necessarily the whole suite.
                state = 'RETESTED'
            if old and (old['subject'], old['state'], old['harness']) == (report['subject'], state, harness):
                continue
            append(db, module, 'test', topic, state, subject=report['subject'], harness=harness)
            changes.append([topic, state])
    return changes, sorted(previous)
