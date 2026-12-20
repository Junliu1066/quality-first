"""Explicit github.com reads only. No checkout, local repository discovery or writes."""
import json
import os
from pathlib import Path
import pwd
import re
import subprocess
import time
from urllib.parse import quote

import coordination


_REF = '''refs(refPrefix:"refs/heads/",first:100,after:$cursor){
  nodes{name target{... on Commit{oid tree{oid}}}}'''
_FIELDS = '''number state baseRefName baseRefOid headRefName headRefOid
             headRepository{nameWithOwner} isDraft mergeable changedFiles'''
_OPEN = '''pullRequests(baseRefName:$base,states:[OPEN],first:100,after:$cursor){
  nodes{''' + _FIELDS + '}'
_MERGED = '''pullRequests(baseRefName:$base,headRefName:$head,states:[MERGED],
  first:100,after:$cursor){nodes{number state baseRefName headRefName headRefOid
  headRepository{nameWithOwner} mergeCommit{oid}}'''
_PAGE = 'totalCount pageInfo{hasNextPage endCursor}}'
_DETAIL = 'pullRequest(number:$number){' + _FIELDS + ''' reviewDecision author{login}
  potentialMergeCommit{oid tree{oid} parents(first:2){nodes{oid} totalCount pageInfo{hasNextPage endCursor}}}
  latestOpinionatedReviews(first:100){nodes{state author{__typename login} commit{oid}}
  totalCount pageInfo{hasNextPage endCursor}}
  reviewThreads(first:100){nodes{isResolved} totalCount pageInfo{hasNextPage endCursor}}}'''


def _executable():
    for prefix in ('/usr/bin', '/opt/homebrew/bin', '/usr/local/bin'):
        executable = Path(prefix) / 'gh'
        if executable.is_file() and os.access(executable, os.X_OK):
            return str(executable)
    raise ValueError('GITHUB_INCOMPLETE')


def _environment():
    # Use trusted OS account configuration, not candidate-controlled HOME, PATH,
    # proxies, pager, extensions, debugging or credential environment overrides.
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    if not home.is_absolute() or home.stat().st_uid != os.getuid() or not home.is_dir():
        raise ValueError('GITHUB_INCOMPLETE')
    return {'HOME': str(home), 'PATH': '/usr/bin:/bin', 'GH_PROMPT_DISABLED': '1',
            'GH_NO_UPDATE_NOTIFIER': '1', 'GH_NO_EXTENSION_UPDATE_NOTIFIER': '1',
            'GH_PAGER': 'cat', 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
            'GIT_TERMINAL_PROMPT': '0', 'GIT_ALLOW_PROTOCOL': ''}


class _Reader:
    def __init__(self, repo):
        self.repo = repo
        self.command = [_executable(), 'api', '--hostname', 'github.com']
        self.env = _environment()
        self.deadline = time.monotonic() + 120
        self.remaining = 240

    def _read(self, *args, payload=b''):
        seconds = min(15, self.deadline - time.monotonic())
        if seconds <= 0 or not self.remaining:
            raise ValueError('GITHUB_INCOMPLETE')
        self.remaining -= 1
        try:
            result = subprocess.run([*self.command, *args], cwd='/', env=self.env,
                                    input=payload, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=seconds, check=True)
            if result.returncode or len(result.stdout) > 8 * 1024 * 1024:
                raise ValueError
            return json.loads(result.stdout.decode('utf-8'))
        except (OSError, subprocess.SubprocessError, ValueError, RecursionError):
            raise ValueError('GITHUB_INCOMPLETE') from None

    def get(self, path):
        return self._read('--method', 'GET', f'repos/{self.repo}/{path}')

    def query(self, fields, **params):
        owner, name = self.repo.split('/')
        types = {'number': 'Int!', 'cursor': 'String', 'head': 'String!', 'base': 'String!'}
        declarations = ''.join(f',${key}:{types[key]}' for key in params)
        query = ('query Snapshot($owner:String!,$name:String!' + declarations + '){'
                 'repository(owner:$owner,name:$name){nameWithOwner ' + fields + '}}')
        # JSON stdin avoids gh -F file expansion, placeholders and argv interpolation.
        payload = json.dumps({'query': query, 'variables': {'owner': owner, 'name': name,
                                                            **params}}).encode()
        response = self._read('--method', 'POST', '--input', '-', 'graphql', payload=payload)
        if response.get('errors'):
            raise ValueError('GITHUB_INCOMPLETE')
        repository = response['data']['repository']
        if repository['nameWithOwner'].lower() != self.repo.lower():
            raise ValueError('GITHUB_STALE')
        return repository

    def pages(self, fields, **variables):
        key = fields.split('(')[0]
        identity = 'name' if key == 'refs' else 'number'
        cursor = None
        rows = {}
        total = None
        while True:
            page = self.query(fields + _PAGE, cursor=cursor, **variables)[key]
            if total is None:
                total = coordination.count(page['totalCount'])
            if total != page['totalCount'] or not isinstance(page['nodes'], list):
                raise ValueError('GITHUB_INCOMPLETE')
            for row in page['nodes']:
                value = row[identity]
                if value in rows:
                    raise ValueError('GITHUB_INCOMPLETE')
                rows[value] = row
            info = page['pageInfo']
            if info['hasNextPage'] is False and len(rows) == total:
                return rows
            cursor = info['endCursor']
            if (info['hasNextPage'] is not True or not isinstance(cursor, str) or not cursor
                    or not page['nodes'] or len(rows) >= total):
                raise ValueError('GITHUB_INCOMPLETE')

    def merged(self, base, head):
        return self.pages(_MERGED, base=base, head=head).values()

    def files(self, number, expected):
        names = set()
        if expected > 3000:
            raise ValueError('GITHUB_INCOMPLETE')
        for start in range(0, expected, 100):
            page = self.get(f'pulls/{number}/files?per_page=100&page={start // 100 + 1}')
            if not isinstance(page, list) or len(page) != min(100, expected - start):
                raise ValueError('GITHUB_INCOMPLETE')
            for item in page:
                path = coordination.text(item['filename'])
                if path in names:
                    raise ValueError('GITHUB_INCOMPLETE')
                names.add(path)
                if 'previous_filename' in item:
                    names.add(coordination.text(item['previous_filename']))
        return names

    def snapshot(self, branch, number):
        refs = self.pages(_REF)
        base = coordination.sha(refs[branch]['target']['oid'])
        opened = self.pages(_OPEN, base=branch)
        findings = []
        branches = coordination.branches(self, branch, refs, findings)
        pulls = coordination.pulls(self, branch, refs, opened, number, findings)
        head = None
        merge_tree = None
        if number is not None:
            if number not in opened:
                raise ValueError('GITHUB_STALE')
            detail = self.query(_DETAIL, number=number)['pullRequest']
            if any(detail[key] != value for key, value in opened[number].items()):
                raise ValueError('GITHUB_STALE')
            head = detail['headRefOid']
            if coordination.same_repo(self.repo, detail):
                merge_tree = coordination.audit(self, quote(branch, safe=''), detail, findings)
            if self.query(_DETAIL, number=number)['pullRequest'] != detail:
                raise ValueError('GITHUB_STALE')
        if self.pages(_OPEN, base=branch) != opened or self.pages(_REF) != refs:
            raise ValueError('GITHUB_STALE')
        return {'base': base, 'head': head, 'mergeTree': merge_tree, 'findings': findings,
                'branches': branches, 'pulls': pulls}


def collect(repo: str, branch: str, number: int | None = None) -> dict:
    if (not isinstance(repo, str) or not re.fullmatch(
            r'[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}', repo)
            or repo.split('/')[1] in ('.', '..') or not isinstance(branch, str)
            or not re.fullmatch(r'[\w][\w./-]{0,254}', branch) or '..' in branch
            or any(not part or part.startswith('.') or part.endswith(('.', '.lock'))
                   for part in branch.split('/'))
            or (number is not None and (type(number) is not int or not 0 < number < 2**31))):
        raise ValueError('GITHUB_INPUT')
    try:
        return _Reader(repo).snapshot(branch, number)
    except (KeyError, TypeError, AttributeError, OSError, OverflowError, UnicodeError):
        raise ValueError('GITHUB_INCOMPLETE') from None
