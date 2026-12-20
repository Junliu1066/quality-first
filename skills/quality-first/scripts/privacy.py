"""Classify common exposed values, never return the matching text or a clearance."""
import base64
import binascii
import re
import unicodedata
from urllib.parse import unquote

# Unanchored searches need a fixed start or a bounded prefix even on minified files.
PATTERNS = (
    ('PRIVATE_KEY', r'-----BEGIN (?:[A-Z0-9-]+ ){0,3}PRIVATE KEY(?: BLOCK)?-----'),
    ('CREDENTIAL_URL', r'[a-z][a-z0-9+.\-]{0,24}://[^/\s?#@]+@'),
    ('EMAIL', r'(?<=[\w.+%-])@[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}'),
    ('PHONE', r'(?<![a-z0-9])(?:(?:\+?86[ -]?)?1[3-9]\d[ -]?\d{4}[ -]?\d{4}|'
              r'\+1[ -]?\d{3}[ -]?\d{3}[ -]?\d{4})(?![a-z0-9])'),
    ('TOKEN', (r'(?:gh[pousr]_|github_pat_|glpat-|xox[baprs]-|(?<![a-z0-9])sk-(?:proj-|live-|ant-)?|'
              r'[rs]k_live_|npm_|pypi-|ya29\.)[a-z0-9_-]{12,}|eyJ[\w-]{8,512}\.[\w-]{8,}\.[\w-]{8,}')),
    ('SECRET', r'(?:AKIA|ASIA)[A-Z0-9]{16}|AIza[\w-]{30,}'),
)
SIGNATURES = {key: re.compile(pattern, re.I) for key, pattern in PATTERNS}

FIELDS = (
    ('PASSWORD', r'pass(?:word|wd|phrase)|pwd|密码|口令'),
    ('ACCOUNT', r'account(?:[ _-]?(?:name|id))?|(?<!-)user(?:[ _-]?(?:name|id))?|login|账[户号]|帐号|用户名'),
    ('SECRET', (r'(?:api|access|secret|private|signing)[ _-]?key(?:[ _-]?id)?|'
               r'(?:client[ _-]?|app[ _-]?)?secret|密钥|秘钥|私钥')),
    ('TOKEN', r'(?:(?:access|auth|refresh|id|api)[ _-]?)?token|令牌|访问凭证'),
    ('AUTHORIZATION', r'authorization'),
    ('COOKIE', r'(?:set-)?cookie|session[ _-]?(?:id|key)'),
    ('RAW_RECEIPT', r'(?:(?:raw|base64|app|signed)[ _-]?)?receipt(?:[ _-]?(?:data|raw|base64|payload)){0,2}|'
                    r'raw[ _-]?(?:body|response|payload)|signed[ _-]?transaction[ _-]?info|'
                    r'purchase[ _-]?token|原始回执|原始收据'),
)
FIELD = re.compile('(?<![a-z0-9])(?:' + '|'.join(
    f'(?P<{key}>{pattern})' for key, pattern in FIELDS) + ')', re.I)
ASSIGN = re.compile(r'''["'`]?\s*(?::=|=>|=(?!=)|[:：]|是|为)\s*(?:["'`]\s*)?(?:Bearer\s+)?''', re.I)
AUTH_SCHEME = re.compile(r'\bBearer\s+', re.I)
# Generic raw fields are also local variables: match data, not calls to encoders.
INLINE = re.compile(r'''\b(?:raw|base64)["']?\s*[:=]\s*(?:["'`][^"'`\s]|[\[{]\s*[^\s\]}]|'''
                    r'''[\w+/=-]{12,}(?=$|[\s,;}\]]))''', re.I)
ENV = re.compile(r'''(?:\$(?:\{[\w.]+\}|\w+)|(?:process|import\.meta)\.env\.\w+|'''
                 r'''os\.(?:getenv\(|environ\[|environ\.get\()["']\w+["'][\])])'''
                 r'''["'`]?[ \t]*(?=$|[\r\n,;#}\]])''')
ESCAPE = re.compile(r'\\(?:u([0-9a-fA-F]{4})|(["\\/nrt]))')
ENCODED = re.compile(r'(?<![\w+/-])[A-Za-z0-9_+/-]{12,}={0,2}(?![\w+/=-])')
INVISIBLE = re.compile(r'[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]')
VALUE_AFTER_SPACE = re.compile(r'[ \t]+(?=[a-zA-Z0-9_$@.+/\-])')


def _unescape(match):
    if match[1]:
        return chr(int(match[1], 16))
    return {'n': '\n', 'r': '\r', 't': '\t'}.get(match[2], match[2])


def _literal(text, start):
    return start < len(text) and text[start] not in '''"'`,;]}''' and not ENV.match(text, start)


def _csv_fields(text):
    # Recognize simple two-column pairs and header/value exports, not arbitrary prose lists.
    previous = []
    for line in text.splitlines():
        if ',' not in line:
            previous = []
            continue
        cells = [part.strip().strip('"') for part in line.split(',')]
        if len(cells) == len(previous):
            for field, value in zip(previous, cells):
                if field and _literal(value, 0):
                    yield field.lastgroup
        previous = [FIELD.fullmatch(cell) for cell in cells]
        if len(cells) == 2 and previous[0] and not previous[1] and _literal(cells[1], 0):
            yield previous[0].lastgroup


def _plain(text):
    found = {key for key, pattern in SIGNATURES.items() if pattern.search(text)}
    if INLINE.search(text):
        found.add('RAW_RECEIPT')
    for field in FIELD.finditer(text):
        separator = ASSIGN.match(text, field.end())
        if not separator and (text[max(0, field.start() - 2):field.start()] == '--' or
                              field[0] in ('密码', '口令', '账号', '帐号', '密钥', '秘钥', '用户名')):
            separator = VALUE_AFTER_SPACE.match(text, field.end())
        if separator and _literal(text, separator.end()):
            found.add(field.lastgroup)
    if any(_literal(text, match.end()) for match in AUTH_SCHEME.finditer(text)):
        found.add('AUTHORIZATION')
    if ',' in text:
        found.update(_csv_fields(text))
    return found


def _normalize(text):
    # Decode to stability or refuse the ambiguous remainder. Bound work on adversarial inputs.
    for _ in range(12):
        before = text
        text = INVISIBLE.sub('', unicodedata.normalize('NFKC', text))
        if '%' in text:
            text = unquote(text)
        if '\\' in text:
            text = ESCAPE.sub(_unescape, text)
        if before == text:
            return text
    return None


def classify(text: str) -> set[str]:
    """Check both original and normalized forms; decode a single Base64 layer, never execute it."""
    normalized = _normalize(text)
    if normalized is None:
        return {'AMBIGUOUS_ENCODING'}
    found = _plain(normalized)
    if normalized != text:
        found.update(_plain(text))
    for match in ENCODED.finditer(normalized):
        value = match[0]
        try:
            data = base64.b64decode(value + '=' * (-len(value) % 4), altchars=b'-_', validate=True)
            plain = _normalize(data.decode('utf-8'))
        except (binascii.Error, UnicodeError):
            continue
        if plain is None or _plain(plain):
            found.add('ENCODED_PRIVATE')
    return found
