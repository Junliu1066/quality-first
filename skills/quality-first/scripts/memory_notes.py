"""Architecture decisions and unverified reports."""
import json
import re
import sys

from memory_store import append, notebook, require, rows, safe_text


def note(value):
    value = value.strip()
    require(0 < len(value) <= 500 and value.isprintable(), 'Use one short, plain-text note')
    safe_text(value)
    return value


def record(args, root, module):
    if args.command == 'confirm':
        with notebook(root, False) as db:
            proposal = next((r for r in rows(db, module) if r['kind'] == 'proposal'), None)
        require(proposal and proposal['state'] == 'DRAFT' and proposal['id'] == args.revision,
                'No matching current proposal')
        require(sys.stdin.isatty() and sys.stdout.isatty(), 'Confirm in a human terminal only')
        print(json.dumps([module, note(proposal['detail'])], ensure_ascii=False))
        require(input(f'确认上述项目约定？输入 CONFIRM {args.revision}: ') == f'CONFIRM {args.revision}', 'Not confirmed')
    else:
        summary = note(args.summary)
        if args.command == 'bug':
            require(re.fullmatch('[A-Za-z0-9_.-]{1,64}', args.ticket), 'Invalid ticket')
            safe_text(args.ticket)
    with notebook(root, True) as db:
        current = rows(db, module)
        if args.command == 'confirm':
            require(proposal in current, 'Proposal changed; read again')
            rev = append(db, module, 'decision', 'architecture', 'ACKNOWLEDGED', proposal['detail'])
            append(db, module, 'proposal', 'architecture', 'APPLIED', proposal['detail'])
        elif args.command == 'propose':
            rev = append(db, module, 'proposal', 'architecture', 'DRAFT', summary)
        else:
            rev = append(db, module, 'bug', args.ticket, 'REPORTED', summary)
    return 0, {'advisory': True, 'revision': rev}
