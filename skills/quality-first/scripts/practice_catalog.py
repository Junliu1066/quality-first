"""Read the installed reference library as data, never as project policy."""
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import unicodedata
from urllib.parse import quote

from benchmark import catalog as baseline
from boundary import load, require


ROOT = Path(__file__).resolve().parents[1] / 'references' / 'practices'
FAMILIES = ('foundations', 'web', 'services', 'platform', 'business')
CHAPTERS = ('clients', 'storage', 'languages', 'design', 'workflows')
PROJECT = {'repo', 'stacks', 'ref', 'license', 'licensePath', 'points'}
POINT = {'topic', 'terms', 'path', 'test', 'ask', 'probe', 'avoid'}
RECHECK_DAYS = 365
LICENSES = {'Apache-2.0', 'Apache-2.0 WITH Swift-exception', 'MIT', 'MIT OR Apache-2.0',
            'BSD-2-Clause', 'BSD-3-Clause', 'BSL-1.0', 'ISC', 'PostgreSQL', 'LGPL-3.0-only',
            'GPL-2.0-only', 'GPL-3.0-only', 'GPL-3.0-or-later', 'AGPL-3.0-only', 'AGPL-3.0-or-later'}
EXAMPLES = {'golang/go:export': 'buffered-output', 'django/django:transaction': 'inner-rollback'}


def normalize(text):
    text = unicodedata.normalize('NFKC', text).casefold()
    return ' '.join(re.sub(r'[_/\-]+', ' ', text).split())


def _read(path):
    require(not path.is_symlink() and path.is_file() and path.stat().st_nlink == 1)
    return load(path)


def document(path):
    return _read(path)[0]


def chapter(name, digest, root=ROOT):
    require(name in (*CHAPTERS, 'synonyms'))
    data, actual = _read(root / (name + '.json'))
    require(actual == digest)
    return data


def _text(value, limit=180):
    return isinstance(value, str) and 0 < len(value) <= limit and value.strip() == value and value.isprintable()


def _link(repo, ref, path):
    if path == '':
        return ''
    require(_text(path, 450) and re.fullmatch(r'[\w./@+()\[\]-]+(?:#L[1-9][0-9]{0,6})?', path))
    name, _, anchor = path.partition('#')
    require(not {'', '.', '..'} & set(name.split('/')))
    return f'https://github.com/{repo}/blob/{ref}/' + quote(name, safe='/@+') + ('#' + anchor if anchor else '')


def _project(entry, family):
    require(isinstance(entry, dict) and entry.keys() == PROJECT)
    repo, ref = entry['repo'], entry['ref']
    require(_text(repo) and re.fullmatch(r'[a-zA-Z0-9-]+/[a-zA-Z0-9_][a-zA-Z0-9_.-]*', repo))
    require(_text(ref, 100) and re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]*', ref))
    require(_text(entry['license'], 100) and entry['license'] in LICENSES | {'review', 'NOASSERTION'})
    stacks = entry['stacks']
    require(isinstance(stacks, list) and 0 < len(stacks) <= 24)
    require(all(_text(t, 48) and t.isascii() and t == t.lower() for t in stacks))
    return dict(repo=repo, ref=ref, stacks=stacks, family=family, license=entry['license'],
                licenseUrl=_link(repo, ref, entry['licensePath']))


def _practice(project, row):
    require(isinstance(row, dict) and row.keys() == POINT)
    require(all(_text(row[k]) for k in ('topic', 'ask', 'probe', 'avoid')))
    require(re.fullmatch('[a-z0-9]+(?:-[a-z0-9]+)*', row['topic']))
    require(isinstance(row['terms'], list) and 5 <= len(row['terms']) <= 12)
    require(all(_text(t, 80) for t in row['terms']))
    require(len({t.casefold() for t in row['terms']}) == len(row['terms']))
    repo, ref = project['repo'], project['ref']
    require(isinstance(row['path'], str) and isinstance(row['test'], str))
    require(row['path'] and row['path'].partition('#')[0] != row['test'].partition('#')[0])
    return dict(project, id=repo.lower() + ':' + row['topic'], topic=row['topic'], terms=row['terms'],
                ask=row['ask'], probe=row['probe'], avoid=row['avoid'], level='navigation',
                source=_link(repo, ref, row['path']), test=_link(repo, ref, row['test']))


def expand(entries, family):
    require(isinstance(entries, list) and 0 < len(entries) <= 250)
    projects, cards = set(), {}
    for entry in entries:
        project = _project(entry, family)
        repo = project['repo'].lower()
        require(repo not in projects)
        projects.add(repo)
        require(isinstance(entry['points'], list) and 0 < len(entry['points']) <= 40)
        for point in entry['points']:
            card = _practice(project, point)
            require(card['id'] not in cards)
            cards[card['id']] = card
    return list(cards.values())


def _originals(keywords):
    # Reuse the original independently pinned source/test/history pairs. No
    # second editable copy of their observations or alteration of QF-BASE-1.
    cards = []
    for row in baseline():
        info = keywords[row['id']]
        prefix = f"https://github.com/{row['repo']}/blob/{row['sha']}/"
        point = dict(topic=row['topic'], terms=info['terms'], path=row['source'].removeprefix(prefix),
                     test=row['test'].removeprefix(prefix), ask=info['ask'], probe=row['probe'], avoid=row['avoid'])
        entry = dict(repo=row['repo'], ref=row['sha'], stacks=[row['stack'], *info['tags']],
                     license=row['license'], licensePath=info['licensePath'], points=[point])
        card, = expand([entry], 'originals')
        card.update(change=row['change'], history=row['delta'], paired=row['paired'], lesson=row['lesson'])
        cards.append(card)
    return cards


def fingerprint(card):
    material = {k: v for k, v in card.items() if k not in ('level', 'checked', 'example')}
    return hashlib.sha256(json.dumps(material, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _digest(value):
    return isinstance(value, str) and re.fullmatch('[a-f0-9]{64}', value)


def level(card, proof, checked, today):
    """Receipts attest past reading of pinned material, not upstream execution."""
    if not isinstance(proof, dict) or not 0 <= (today - checked).days <= RECHECK_DAYS:
        return 'navigation'
    if not re.fullmatch('[a-f0-9]{40}', card['ref']) or card['license'] not in LICENSES:
        return 'navigation'
    if not card['licenseUrl'] or not all(re.search(r'#L(?:[2-9]|[1-9]\d+)$', card[k]) for k in ('source', 'test')):
        return 'navigation'
    if proof.get('content') != fingerprint(card) or not all(
            _digest(proof.get(k)) for k in ('source', 'test', 'license')):
        return 'navigation'
    return 'verified'


def materials(root=ROOT):
    require(root.resolve() == root.absolute() and root.is_dir())
    cards = _originals(document(root / 'originals.json'))
    repos = {card['repo'].lower() for card in cards}
    for family in FAMILIES:
        batch = expand(document(root / (family + '.json')), family)
        added = {card['repo'].lower() for card in batch}
        require(not added & repos)
        repos.update(added)
        cards.extend(batch)
    return cards


def _experiment(root, register):
    path = root.parent / 'transfer.md'
    require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1)
    require(path.stat().st_size <= 65536)
    return hashlib.sha256(path.read_bytes()).hexdigest() == register['guide']


def load_catalog(root=ROOT, *, today=None):
    cards = materials(root)
    register = document(root / 'evidence.json')
    require(isinstance(register, dict) and register.get('schema') == 'qf-sources/1')
    proofs = register['records']
    require(isinstance(proofs, dict) and proofs.keys() == {card['id'] for card in cards})
    require(register['vocabulary'] == _read(root / 'vocabulary.json')[1])
    checked = date.fromisoformat(register['checked'])
    now = today or date.today()
    example_available = _experiment(root, register)
    for card in cards:
        proof = proofs[card['id']]
        require(isinstance(proof, dict) and proof.get('content') == fingerprint(card))
        require(_digest(proof.get('source')))
        card['level'] = level(card, proof, checked, now)
        card['checked'] = checked.isoformat()
        if (card['level'] == 'verified' and card['id'] in EXAMPLES and example_available
                and _digest(proof.get('experiment')) and proof['experiment'] == register['experiment']):
            card.update(level='practice', example='references/transfer.md#' + EXAMPLES[card['id']])
    return cards
