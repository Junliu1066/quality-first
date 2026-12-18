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


def select(cards, stacks, topic=None) -> list[dict]:
    if not stacks:
        return []
    return [card for card in cards if card['stack'] in stacks
            and (topic is None or card['topic'] == topic)]
