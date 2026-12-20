"""External references are inert candidates tied to a local decision revision."""
import json
import re

from memory_notes import note
from memory_store import PIN as PIN  # Shared with benchmark_rules; preserve its existing import.
from memory_store import append, notebook, require, rows, safe_source, safe_text


def register(commands):
    cmd = commands.add_parser('learn')
    cmd.add_argument('topic')
    for key in ('source', 'license', 'lesson', 'applies', 'exclude', 'counterexample', 'control'):
        cmd.add_argument('--' + key, required=True)
    cmd.add_argument('--decision', type=int, required=True)


def decision_id(records):
    return next((r['id'] for r in records if r['kind'] == 'decision'), 0)


def recall(records):
    current = decision_id(records)
    for row in records:
        if row['kind'] == 'reference':
            row['detail'] = json.loads(row['detail'])
            if row['detail']['decision'] != current:
                row['state'] = 'REVIEW_REQUIRED'
    return records


def learn(args, root):
    require(re.fullmatch('[A-Za-z0-9_-]{1,64}', args.topic), 'Invalid topic')
    safe_source(args.source)
    safe_text(args.topic)
    card = {key: note(getattr(args, key)) for key in
            ('license', 'lesson', 'applies', 'exclude', 'counterexample', 'control')}
    require(card['control'] != card['counterexample'] and card['applies'] != card['exclude'],
            'Provide distinct conditions and examples')
    card.update(source=args.source, decision=args.decision)
    detail = json.dumps(card, ensure_ascii=False, sort_keys=True)
    with notebook(root, True) as db:
        current = rows(db, args.module)
        require(args.decision == decision_id(current), 'Re-read current decision')
        existing = next((r for r in current if r['kind'] == 'reference' and r['topic'] == args.topic), None)
        if existing and existing['detail'] == detail:
            rev = existing['id']
        else:
            rev = append(db, args.module, 'reference', args.topic, 'CANDIDATE', detail)
    return 0, {'advisory': True, 'revision': rev, 'state': 'CANDIDATE'}
