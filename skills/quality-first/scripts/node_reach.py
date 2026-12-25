"""Read bounded raw V8 profiles from a single trusted, managed Node test run."""
import json
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

from boundary import require, unique
from native_results import MAX_LINES, MAX_PATH_CHARS

MAX_BYTES = 32 * 1024 * 1024
MAX_SOURCE = 2 * 1024 * 1024


def _ranges(functions, length):
    # The first V8 function is the module itself. A module load is not a call.
    require(isinstance(functions, list) and functions)
    for index, function in enumerate(functions):
        spans = function['ranges']
        require(isinstance(spans, list) and spans)
        for position, span in enumerate(spans):
            start, end, count = span['startOffset'], span['endOffset'], span['count']
            require(all(type(n) is int for n in (start, end, count)))
            require(0 <= start <= end <= length and count >= 0)
            if not position:
                left, right = start, end
                if not index:
                    require(left == 0 and right == length and function['functionName'] == '')
            require(left <= start <= end <= right)
            if index and start < end:
                yield start, -end, count


def _lines(source, functions):
    # V8 offsets count UTF-16 code units, including both characters of CRLF.
    text = source.decode('utf-8')
    length = len(text.encode('utf-16-le')) // 2
    spans = iter(sorted(_ranges(functions, length)))
    pending = next(spans, None)
    stack = []
    offset = 0
    for number, line in enumerate(text.splitlines(keepends=True), 1):
        content = line.lstrip()
        first = offset + len(line) - len(content)
        offset += len(line.encode('utf-16-le')) // 2
        if not content or content.startswith(('//', '/*', '}', ']')):
            continue
        # A zero-count branch or uncalled nested function masks its outer range.
        hit = False
        while pending and pending[0] < offset:
            start, negative_end, count = pending
            while stack and stack[-1][0] <= start:
                stack.pop()
            if start > first and stack and stack[-1][1]:
                hit = True
            require(not stack or -negative_end <= stack[-1][0])
            stack.append((-negative_end, count))
            if start > first and count:
                hit = True
            pending = next(spans, None)
        while stack and stack[-1][0] <= first:
            stack.pop()
        if hit or stack and stack[-1][1]:
            yield number


def observe(folder, root, tests):
    seen, hits = set(), {}
    budget, source_budget = MAX_BYTES, MAX_BYTES
    lines_left, chars_left = MAX_LINES, MAX_PATH_CHARS
    for index, path in enumerate(folder.iterdir()):
        require(index < 256 and re.fullmatch(r'coverage-\d+-\d+-\d+\.json', path.name))
        require(not path.is_symlink() and path.is_file() and path.stat().st_nlink == 1)
        with path.open('rb') as stream:
            raw = stream.read(budget + 1)
        budget -= len(raw)
        require(budget >= 0)
        entries = json.loads(raw, object_pairs_hook=unique)['result']
        require(isinstance(entries, list) and entries)
        for entry in entries:
            url = entry['url']
            require(isinstance(url, str))
            if not url.startswith('file:'):
                continue
            parsed = urlsplit(url)
            require(not parsed.netloc)
            file = Path(unquote(parsed.path, errors='strict'))
            require('..' not in file.parts)
            if not file.is_relative_to(root):
                continue
            name = file.relative_to(root).as_posix()
            require(name.isprintable() and ':' not in name and '\\' not in name)
            require(file.resolve(strict=True) == file and file.is_file())
            size = file.stat().st_size
            source_budget -= size
            require(size <= MAX_SOURCE and source_budget >= 0)
            lines = set(_lines(file.read_bytes(), entry['functions']))
            if name in tests:
                seen.add(name)
            elif lines and file.suffix in ('.js', '.mjs', '.cjs') and 'node_modules' not in file.parts:
                if name not in hits:
                    chars_left -= len(name)
                    hits[name] = set()
                lines_left -= len(lines - hits[name])
                require(lines_left >= 0 and chars_left >= 0)
                hits[name].update(lines)
    require(seen == tests and tests)
    return {'state': 'observed', 'cases': {'suite': {key: sorted(value) for key, value in hits.items()}}}
