"""Optional reading index. Only bundled Markdown names can become pointers."""
from pathlib import Path
import re

from boundary import load

ROOT = Path(__file__).resolve().parents[1] / 'references'


def index():
    path = ROOT / 'navigation.json'
    try:
        if ROOT.is_symlink() or path.is_symlink() or not path.is_file() or path.stat().st_size > 16384:
            return {}
        raw, _ = load(path)
        if not isinstance(raw, dict):
            return {}
        guides = {}
        for section in ('codes', 'domains', 'stacks'):
            entries = raw.get(section, {})
            if not isinstance(entries, dict):
                return {}
            for key, topic in entries.items():
                if not isinstance(topic, str) or not re.fullmatch('[a-z][a-z0-9-]{0,48}', topic):
                    continue
                guide = ROOT / f'{topic}.md'
                if not guide.is_symlink() and guide.is_file():
                    guides[section, key] = f'references/{guide.name}'
        return guides
    except (OSError, ValueError, RecursionError):
        return {}


def guide_for(domain, code, guides=None):
    if guides is None:
        guides = index()
    if domain in ('privacy', 'behavior'):
        return guides.get(('domains', domain))
    return guides.get(('codes', code)) or guides.get(('domains', domain))


def summarize(result):
    """Index order sets reading priority, not finding severity. One lead per guide."""
    observed = {row['code'] for row in result['findings']}
    choices = {}
    for (section, key), guide in index().items():
        if section == 'codes' and key in observed:
            choices.setdefault(guide, dict(code=key, guide=guide))
            if len(choices) == 3:
                break
    return list(choices.values())
