"""External references are inert candidates tied to a local decision revision."""
import json
import re

from memory_notes import note
from memory_store import append, notebook, require, rows

PIN = re.compile(r'https://github\.com/[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+/blob/[0-9a-f]{40}/'
                 r'[A-Za-z0-9_.@/-]+(?:#L[1-9][0-9]*(?:-L[1-9][0-9]*)?)?')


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
    require(len(args.source) <= 512 and PIN.fullmatch(args.source), 'Use a pinned GitHub blob URL')
    require(not set(args.source[8:].split('/')) & {'', '.', '..'}, 'Invalid source path')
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
