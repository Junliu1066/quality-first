"""Match local comparisons to the affected object and event, separately from upstream facts."""
import hashlib
import re

from boundary import require
from practice_catalog import CHAPTERS, ROOT, chapter, document, normalize

FIELDS = {'topic', 'ref', 'stacks', 'object', 'event', 'ask', 'probe', 'avoid'}
PLATFORMS = {
    'android': ('android', '安卓', 'jetpack', 'activity', 'viewmodelscope', 'room dao', '转屏', '横竖屏'),
    'ios': ('ios', 'iphone', 'uikit', 'swiftui', 'uitableview', 'viewcontroller'),
    'desktop': ('desktop', '桌面', 'electron', 'tauri', 'macos', 'windows', 'tray icon'),
    'web': ('web', 'browser', '浏览器', 'react', 'vue', 'angular', 'svelte', '网页', '前端'),
}
LANGUAGES = {'python', 'java', 'kotlin', 'swift', 'rust', 'typescript', 'javascript', 'go',
             'ruby', 'scala', 'cpp', 'csharp', 'dart', 'php'}
SYNONYMS = {'typescript': ('ts',), 'javascript': ('js', 'node.js'), 'python': ('python3', 'pytest'),
            'cpp': ('c++',), 'csharp': ('c#', '.net'), 'go': ('golang', 'goroutine'),
            'swift': ('swiftui',), 'kotlin': ('kotlinx',), 'java': ('jvm',)}
TEST_TOPICS = frozenset('per-test-workspace swift-async-boundary test-route-outbound coroutine-test-time '
                       'test-business-time test-replay-effect web-component-response-test mock-decision-boundary '
                       'fake-clock-boundary browser-event-wait browser-context-cleanliness keyboard-behavior-test '
                       'android-device-coverage android-storage-reopen ios-relaunch-test http-contract-integration '
                       'backend-race-reproduction transaction-test-visibility independent-behavior-oracle'.split())


def _text(value, maximum=180):
    return isinstance(value, str) and value.isprintable() and value.strip() == value and 0 < len(value) <= maximum


def _guide(name, digest):
    require(re.fullmatch('[a-z][a-z-]+', name))
    path = ROOT.parent / (name + '.md')
    require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1 and path.stat().st_size <= 65536)
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == digest)
    return data.decode('utf-8').splitlines()


def _origin(ref, sources, guides):
    require(_text(ref))
    if ref in sources:
        source = sources[ref]
        return dict(repo=source['repo'], source=source['source'], ref=source['ref'],
                    license=source['license'], licenseUrl=source['licenseUrl'], originStacks=source['stacks'])
    match = re.fullmatch(r'guide:([a-z][a-z-]+)#L([1-9][0-9]{0,3})', ref)
    require(match)
    name, number = match[1], int(match[2])
    require(name in guides)
    lines = guides[name]
    require(1 < number <= len(lines) and lines[number-1].strip())
    return dict(repo='quality-first', source=f'references/{name}.md#L{number}', originStacks=[])


def _group(words, *, minimum=3):
    require(isinstance(words, list) and minimum <= len(words) <= 22)
    require(all(_text(word, 80) for word in words))
    require(any(word.isascii() for word in words) and any(re.search('[一-鿿]', word) for word in words))
    return frozenset(map(normalize, words))


def expand(rows, name, sources, guides=None):
    require(name in CHAPTERS and isinstance(rows, list) and 0 < len(rows) <= 128)
    seen = set()
    result = []
    for row in rows:
        require(isinstance(row, dict) and row.keys() == FIELDS)
        require(all(_text(row[key]) for key in ('topic', 'ask', 'probe', 'avoid')))
        topic = row['topic']
        require(re.fullmatch('[a-z0-9]+(?:-[a-z0-9]+)*', topic) and topic not in seen)
        seen.add(topic)
        stacks = row['stacks']
        require(isinstance(stacks, list) and len(stacks) <= 10)
        require(all(_text(s, 48) and s.isascii() and s == s.lower() for s in stacks))
        result.append(dict(_origin(row['ref'], sources, guides or {}), id=f'comparison/{name}:{topic}',
                           family=name, topic=topic, stacks=stacks, kind='synthetic-comparison',
                           comparisonFile=f'references/practices/{name}.json',
                           level='navigation', inspiredBy=row['ref'], ask=row['ask'], probe=row['probe'],
                           avoid=row['avoid'], objects=_group(row['object']), events=_group(row['event'])))
    return result


def comparisons(cards):
    sources = {c['id']: c for c in cards}
    register = document(ROOT / 'evidence.json')
    pins = register['comparisons']
    require(isinstance(pins, dict) and pins.keys() == set(CHAPTERS))
    digests = register['comparisonGuides']
    require(isinstance(digests, dict) and 0 < len(digests) <= 32)
    guides = {k: _guide(k, v) for k, v in digests.items()}
    rows = chapter('synonyms', register['synonyms'])
    require(isinstance(rows, list) and all(isinstance(r, dict) and r.keys() == {'topic', 'groups'} for r in rows))
    aliases = {r['topic']: r['groups'] for r in rows}
    require(len(aliases) == len(rows))
    for name in CHAPTERS:
        for card in expand(chapter(name, pins[name]), name, sources, guides):
            pair = aliases.pop(card['topic'])
            require(isinstance(pair, list) and len(pair) == 2)
            card['aliases'] = (_group(pair[0], minimum=2), _group(pair[1], minimum=2))
            yield card
    require(not aliases)


def explicit_scope(text, stacks):
    from practice_terms import contains

    named = {key for key, words in PLATFORMS.items() if any(contains(text, word) for word in words)}
    langs = {key for key in LANGUAGES if any(contains(text, word) for word in (key, *SYNONYMS.get(key, ())))}
    return frozenset(named | langs | set(stacks))


def _overlap(card, query):
    labels = set(card['stacks'])
    explicit = query.scope
    platforms = labels & PLATFORMS.keys()
    requested = (explicit & PLATFORMS.keys()) or (query.stacks & PLATFORMS.keys())
    if platforms and requested and not platforms & requested:
        return None
    languages = labels & LANGUAGES
    chosen = (explicit & LANGUAGES) or (query.stacks & LANGUAGES)
    if card['family'] == 'languages' and chosen and languages and not languages & chosen:
        return None
    return (query.stacks | explicit) & labels


def _signals(card, query):
    # A project hint can help resolve an event; it is never an action itself.
    subjects = set(card['objects']) | set(card['topic'].split('-'))
    if 'conversation' in subjects:
        subjects.add('chat')
    if subjects & {'model', 'llm', 'inference', 'retrieval'}:
        subjects.add('ai')
    return subjects & query.signals


def rank(card, query):
    from practice_terms import contains, independent

    same = _overlap(card, query)
    if same is None:
        return None
    exact = query.topic == normalize(card['topic'])
    testing = card['topic'] in TEST_TOPICS
    if testing and not (query.testing or exact):
        return None
    obj = {s for s in card['objects'] if contains(query.text, s)}
    events = {s for s in card['events'] if contains(query.text, s)}
    primary = obj | events
    # Broader synonyms must be corroborated by another, independent clue.
    extra_objects, extra_events = card.get('aliases', ((), ()))
    obj.update(s for s in extra_objects if contains(query.text, s))
    events.update(s for s in extra_events if contains(query.text, s))
    # A phrase such as "window closed" may have a subject or modifier between
    # the noun and the verb. Require a whole object before relaxing adjacency.
    if obj and not events:
        for phrase in card['events'].union(extra_events):
            parts = phrase.split()
            if len(parts) < 2 or not phrase.isascii() or not any(part in obj for part in parts):
                continue
            actions = [part for part in parts if part not in obj and len(part) >= 4]
            if actions and all(contains(query.text, part) for part in parts):
                events.update(actions)
    hints = _signals(card, query)
    distinct = independent(obj | events)
    if (not exact and not same and card['family'] == 'clients' and len(distinct) <= 2
            and not obj.difference({'request', 'requests', 'task', 'tasks', 'view', 'views',
                                    '请求', '加载', '数据', '页面', '界面', '进程', '应用'})):
        return None
    if exact:
        score = 75
    elif obj and events and len(distinct) >= 2:
        score = (32 if primary else 26) + 6 * min(len(distinct) - 2, 3)
    elif hints and events and (len(events) >= 2 or _specific(distinct[0], True)):
        score = 24
    elif same and events and len(distinct) >= 2:
        score = 21
    elif same and primary and _specific(distinct[0], bool(events)):
        score = 14 + 4 * bool(obj)
    else:
        return None
    # Many labels from one broad platform are not independent observations.
    score += 6 * bool(same) + 5 * bool(same & query.scope) + 4 * bool(hints)
    if testing and query.testing:
        score += 8
    if len(independent(primary)) > 1:
        score += 4
    score += sum(min(len(w) if not w.isascii() else len(w)//2, 6) for w in distinct[:3])
    return score, dict(terms=distinct[:4], objects=independent(obj)[:2],
                       events=independent(events)[:2], stacks=sorted(same)[:4], signals=sorted(hints)[:3])


def _specific(term, event):
    if term in {'controller', 'controllers', 'application', 'desktop app', '桌面程序', '桌面应用', '输入框', '数据库',
                'authorization', 'background', 'background job', 'request', 'requests', 'subscriptions'}:
        return False
    if not term.isascii():
        return len(term) >= (4 if event else 3)
    return len(term) >= 9 and (' ' in term or len(term) >= 11)
