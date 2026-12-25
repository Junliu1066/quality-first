"""Match benchmark cards offline using production filenames only."""
from pathlib import Path
import re
import stat


STACKS = {'.py': 'python', '.go': 'go', '.java': 'java', '.rs': 'rust', '.vue': 'vue',
          '.kt': 'kotlin', '.swift': 'swift',
          '.js': 'javascript', '.jsx': 'javascript', '.mjs': 'javascript', '.cjs': 'javascript',
          '.ts': 'typescript', '.tsx': 'typescript', '.mts': 'typescript', '.cts': 'typescript'}
SKIP = {'node_modules', 'vendor', 'dist', 'build', 'test', 'tests', '__tests__',
        'spec', 'specs', 'testdata', 'conftest.py', 'androidtest', 'package.swift'}
TEST = re.compile(r'(^|[._-])(tests?|specs?)([._-]|$)', re.IGNORECASE)


def detect(root: Path) -> list[str]:
    """Reject incomplete scans rather than returning partial evidence."""
    found = set()
    pending = [root]
    try:
        if not stat.S_ISDIR(root.lstat().st_mode):
            raise ValueError(f'not a project directory: {root}')
        while pending:
            for path in pending.pop().iterdir():
                if path.name.startswith('.') or path.name.lower() in SKIP:
                    continue
                mode = path.lstat().st_mode
                if stat.S_ISDIR(mode):
                    if path.name.endswith('Tests'):
                        continue
                    pending.append(path)
                elif stat.S_ISREG(mode) and path.suffix.lower() in STACKS:
                    if TEST.search(path.stem) or path.stem.endswith(('Test', 'Tests', 'Spec')):
                        continue
                    found.add(STACKS[path.suffix.lower()])
    except OSError as exc:
        raise ValueError(f'cannot scan {root}: {exc}') from exc
    return sorted(found)


def select(cards, stacks, topic=None, *, local=()) -> list[dict]:
    """Keep stack discovery exhaustive; shortlist only for an explicit subject.

    Local pairs are supplied in preference order by the reviewer, not inferred
    from matching filenames or read from the candidate repository.
    """
    if not stacks:
        return []
    if topic is None:
        return [card for card in cards if card['stack'] in stacks]
    for card in local:
        if (card.get('stack') in stacks and card.get('topic') == topic
                and all(isinstance(card.get(k), str) and card[k].strip() for k in ('source', 'test', 'avoid'))):
            return [card]
    hits = []
    seen_ids, seen_pairs = set(), set()
    for card in cards:
        if card['stack'] not in stacks or card['topic'] != topic:
            continue
        identity = card.get('id')
        pair = card.get('source'), card.get('test')
        if identity in seen_ids or pair in seen_pairs:
            continue
        if identity:
            seen_ids.add(identity)
        if all(pair):
            seen_pairs.add(pair)
        hits.append(card)
        if len(hits) == 2:
            break
    return hits
