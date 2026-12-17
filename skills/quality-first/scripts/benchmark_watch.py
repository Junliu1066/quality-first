"""Compare pinned files against one current upstream revision; metadata only."""
import json
import subprocess

from boundary import require


def github(endpoint):
    proc = subprocess.run(['gh', 'api', '--hostname', 'github.com', endpoint],
                          capture_output=True, timeout=20, check=False)
    require(proc.returncode == 0)
    return json.loads(proc.stdout)


def inspect(card, fetch=github):
    prefix = 'repos/' + card['repo']
    head = fetch(prefix + '/commits/HEAD')['sha']
    changes = []
    for key in ('source', 'test'):
        path = card[key].split('/blob/' + card['sha'] + '/')[1].split('#')[0]
        def blob(rev):
            data = fetch(f'{prefix}/contents/{path}?ref={rev}')
            require(data['type'] == 'file' and data['sha'])
            return data['sha']
        if blob(card['sha']) != blob(head):
            changes.append(key)
    return (2 if changes else 0), {'id': card['id'], 'head': head, 'pinned': card['sha'],
                                  'changed': changes, 'authorized': False,
                                  'status': 'REVIEW_REQUIRED' if changes else 'FILES_UNCHANGED'}
