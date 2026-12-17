"""Architecture decisions and unverified reports."""
import json
import re
import sys

from memory_store import append, notebook, require, rows


def note(value):
    value = value.strip()
    require(0 < len(value) <= 500 and value.isprintable(), 'Use one short, plain-text note')
    require(not re.search(r'(?i)(/users/|/home/|://|bearer\s|private key|ghp_|sk-|password|token\s*[:=])', value),
            'Remove private data before recording')
    return value


def record(args, root, module):
    if args.command == 'confirm':
        with notebook(root, False) as db:
            proposal = next((r for r in rows(db, module) if r['kind'] == 'proposal'), None)
        require(proposal and proposal['state'] == 'DRAFT' and proposal['id'] == args.revision,
                'No matching current proposal')
        require(sys.stdin.isatty() and sys.stdout.isatty(), 'Confirm in a human terminal only')
        print(json.dumps([str(root), module, proposal['detail']], ensure_ascii=False))
        require(input(f'确认上述项目约定？输入 CONFIRM {args.revision}: ') == f'CONFIRM {args.revision}', 'Not confirmed')
    with notebook(root, True) as db:
        current = rows(db, module)
        if args.command == 'confirm':
            require(proposal in current, 'Proposal changed; read again')
            rev = append(db, module, 'decision', 'architecture', 'ACKNOWLEDGED', proposal['detail'])
            append(db, module, 'proposal', 'architecture', 'APPLIED', proposal['detail'])
        elif args.command == 'propose':
            rev = append(db, module, 'proposal', 'architecture', 'DRAFT', note(args.summary))
        else:
            require(re.fullmatch('[A-Za-z0-9_.-]{1,64}', args.ticket), 'Invalid ticket')
            rev = append(db, module, 'bug', args.ticket, 'REPORTED', note(args.summary))
    return 0, {'advisory': True, 'revision': rev}
