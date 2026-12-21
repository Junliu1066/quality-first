"""Classify collaboration evidence without returning repository-controlled text."""
import re


def count(value):
    if type(value) is not int or value < 0:
        raise ValueError('GITHUB_INCOMPLETE')
    return value


def text(value):
    if not isinstance(value, str) or not value:
        raise ValueError('GITHUB_INCOMPLETE')
    return value


def sha(value):
    if not re.fullmatch('[0-9a-f]{40}', text(value)):
        raise ValueError('GITHUB_INCOMPLETE')
    return value


def _note(findings, code, level='gap'):
    item = {'code': code, 'level': level}
    if item not in findings:
        findings.append(item)


def same_repo(repo, row):
    source = row['headRepository']
    return source is not None and text(source['nameWithOwner']).lower() == repo.lower()


def _distance(api, base, head):
    if base == head:
        return 0, 0
    # Only graph counts are consumed, not the truncated commit or file arrays.
    data = api.get(f'compare/{base}...{head}?per_page=1')
    ahead, behind = count(data['ahead_by']), count(data['behind_by'])
    if data['base_commit']['sha'] != base or not (ahead or behind):
        raise ValueError('GITHUB_INCOMPLETE')
    return ahead, behind


def _history(api, branch, name, base, head):
    # Branch names can be reused (including by forks). Check both ancestry
    # directions: merge commit -> current base and old PR head -> current tip.
    advanced = False
    for item in api.merged(branch, name):
        if (item['state'] != 'MERGED' or item['baseRefName'] != branch
                or item['headRefName'] != name or not same_repo(api.repo, item)):
            continue
        merged = sha(item['mergeCommit']['oid'])
        old = sha(item['headRefOid'])
        if _distance(api, base, merged)[0]:
            continue
        if old == head:
            return 'merged'
        if not _distance(api, old, head)[1]:
            advanced = True
    return 'after_merge' if advanced else 'diverged'


def branches(api, branch, refs, findings):
    target = refs[branch]['target']
    base = sha(target['oid'])
    rows = []
    for name, ref in refs.items():
        text(name)
        head = sha(ref['target']['oid'])
        same = sha(ref['target']['tree']['oid']) == target['tree']['oid']
        ahead, behind = _distance(api, base, head)
        if name == branch:
            state = 'target'
        elif head == base:
            state = 'current'
        elif not ahead:
            state = 'merged'
        elif same:
            state = 'equivalent'
        elif not behind:
            state = 'advanced'
        else:
            state = _history(api, branch, name, base, head)
        if state in ('diverged', 'after_merge'):
            _note(findings, 'GITHUB_BEHIND', 'warn')
        rows.append({'sha': head[:12], 'ahead': ahead, 'behind': behind,
                     'sameTree': same, 'state': state})
    return rows


def pulls(api, branch, refs, opened, selected, findings):
    rows, paths = [], {}
    for number, item in opened.items():
        if not count(number) or type(item['isDraft']) is not bool:
            raise ValueError('GITHUB_INCOMPLETE')
        head = sha(item['headRefOid'])
        local = same_repo(api.repo, item)
        if (item['state'] != 'OPEN' or item['baseRefName'] != branch
                or item['baseRefOid'] != refs[branch]['target']['oid']
                or (local and refs[item['headRefName']]['target']['oid'] != head)):
            raise ValueError('GITHUB_STALE')
        level = 'block' if selected == number else 'warn'
        if not local:
            _note(findings, 'GITHUB_CROSS_REPO', 'gap' if selected == number else 'warn')
        state = 'open'
        if item['isDraft']:
            state = 'draft'
            _note(findings, 'GITHUB_DRAFT', level)
        if item['mergeable'] == 'CONFLICTING':
            state = 'conflict'
            _note(findings, 'GITHUB_CONFLICT', level)
        elif item['mergeable'] != 'MERGEABLE':
            state = 'unknown'
            _note(findings, 'GITHUB_MERGE_UNKNOWN')
        files = count(item['changedFiles'])
        paths[number] = api.files(number, files)
        rows.append({'number': number, 'state': state, 'sha': head[:12],
                     'files': files, 'sameRepo': local})
    for row in rows:
        number = row['number']
        row['overlap'] = sorted(k for k, values in paths.items()
                                if k != number and not paths[number].isdisjoint(values))
        if row['overlap']:
            _note(findings, 'GITHUB_OVERLAP', 'warn')
    return rows


def _nodes(page):
    nodes = page['nodes']
    if (not isinstance(nodes, list) or count(page['totalCount']) != len(nodes)
            or page['pageInfo']['hasNextPage'] is not False):
        raise ValueError('GITHUB_INCOMPLETE')
    return nodes


def _review(api, detail, required, findings):
    threads = _nodes(detail['reviewThreads'])
    if any(thread['isResolved'] is not True for thread in threads):
        _note(findings, 'GITHUB_DISCUSSION', 'block')
    if detail['reviewDecision'] == 'CHANGES_REQUESTED':
        _note(findings, 'GITHUB_CHANGES_REQUESTED', 'block')
    author = text(detail['author']['login']).lower()
    approved = set()
    for review in _nodes(detail['latestOpinionatedReviews']):
        if review['state'] == 'CHANGES_REQUESTED':
            _note(findings, 'GITHUB_CHANGES_REQUESTED', 'block')
        if (review['state'] != 'APPROVED' or review['commit']['oid'] != detail['headRefOid']
                or review['author']['__typename'] != 'User'):
            continue
        reviewer = text(review['author']['login'])
        if reviewer.lower() == author or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}', reviewer):
            continue
        access = api.get(f'collaborators/{reviewer}/permission')
        if (text(access['user']['login']).lower() == reviewer.lower()
                and access['permission'] in ('admin', 'write', 'maintain')):
            approved.add(reviewer.lower())
    if detail['reviewDecision'] != 'APPROVED' or len(approved) < max(1, required):
        _note(findings, 'GITHUB_APPROVAL_MISSING')
    return approved


def _checks(api, head, policy, findings):
    # A successful legacy status does not authenticate a required GitHub App.
    statuses = api.get(f'commits/{head}/status?per_page=100')
    if (statuses['sha'] != head or not isinstance(statuses['statuses'], list)
            or count(statuses['total_count']) != len(statuses['statuses'])):
        raise ValueError('GITHUB_INCOMPLETE')
    legacy = {text(status['context']) for status in statuses['statuses']}
    data = api.get(f'commits/{head}/check-runs?filter=latest&per_page=100')
    runs = data['check_runs']
    if not isinstance(runs, list) or count(data['total_count']) != len(runs):
        raise ValueError('GITHUB_INCOMPLETE')
    checks = policy['checks']
    if not isinstance(checks, list) or not isinstance(policy['contexts'], list):
        raise ValueError('GITHUB_INCOMPLETE')
    if not checks or set(policy['contexts']) != {text(row['context']) for row in checks}:
        _note(findings, 'GITHUB_CHECK_SOURCE')
    for rule in checks:
        app = rule['app_id']
        name = rule['context']
        matches = [run for run in runs if run['name'] == name]
        if (type(app) is not int or app <= 0 or len(matches) != 1 or name in legacy
                or count(matches[0]['app']['id']) != app or matches[0]['head_sha'] != head):
            _note(findings, 'GITHUB_CHECK_SOURCE')
        elif matches[0]['status'] != 'completed' or matches[0]['conclusion'] != 'success':
            _note(findings, 'GITHUB_CHECK_UNSUCCESSFUL', 'block')
    return statuses, runs


def audit(api, branch, detail, findings):
    commits = [detail['headRefOid']]
    merge = detail['potentialMergeCommit']
    tree = None
    if merge is None:
        _note(findings, 'GITHUB_MERGE_UNKNOWN')
    else:
        parents = [sha(node['oid']) for node in _nodes(merge['parents'])]
        if parents != [detail['baseRefOid'], detail['headRefOid']] or merge['oid'] in parents:
            raise ValueError('GITHUB_STALE')
        commits.append(sha(merge['oid']))
        tree = sha(merge['tree']['oid'])

    path = f'branches/{branch}/protection'
    policy = api.get(path)
    approvals = policy.get('required_pull_request_reviews')
    checks = policy.get('required_status_checks')
    if not approvals or not checks:
        _note(findings, 'GITHUB_PROTECTION')
    required = count(approvals['required_approving_review_count']) if approvals else 1

    # Permissions and check runs can change even without a new push.
    def evidence():
        approved = _review(api, detail, required, findings)
        results = [_checks(api, commit, checks, findings) for commit in commits] if checks else []
        return approved, results

    first = evidence()
    if api.get(path) != policy or first != evidence():
        raise ValueError('GITHUB_STALE')
    return tree
