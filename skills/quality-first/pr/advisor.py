"""Build host-agent work from observed changes. Public reads cannot authorize a decision."""
import hashlib
import subprocess

from benchmark import catalog


# Only these exact, immutable source/test pairs are reachable over the network.
PAIRS = {
    'go-json': ('golang/go', 'a9ce111d580581fb925ae88f125c69b7d93504ea',
                ('src/encoding/json/encode.go', 735, '4012d78aa8236f3067a6330ddf2f719c7e59b262fcf4fff5e51b4abd1ccba235'),
                ('src/encoding/json/encode_test.go', 52, '5000f2a49757eedeb9896f7b530004bb56adc2a476aee6c37abde5bb5f738f1c')),
    'python-ast': ('python/cpython', '01104ce1beb3135c2e0c01ec835b994c1f55a1c0',
                   ('Lib/ast.py', 30, '7514eb7df98b1b76eab160ca2a83e6e9a9f3219a4659808cd9fd278b524ede1b'),
                   ('Lib/test/test_ast/test_ast.py', 122, 'dd04c8d7f100b9f40954622d2e1cd3315ec07d0e62bb76225ecb6acda20afa2e')),
    'ts-parser': ('microsoft/TypeScript', 'c63de15a992d37f0d6cec03ac7631872838602cb',
                  ('src/compiler/parser.ts', 1344, 'dcddb577aa14f455193ca98c7c069217a0c523466fc777b985a7aefbd8dafc8e'),
                  ('src/testRunner/unittests/incrementalParser.ts', 124, '7e77ce3163a8b767cee30e3bbd2e0e2709090a2860361e56c1d4da7902834c1a')),
    'sqlite-alter': ('sqlite/sqlite', '8ed5e7365e6f12f427910188bbf6b254daad2ef6',
                     ('src/alter.c', 2172, '36c4b6b97a9c1cf8d579c06ac367d0b08cbff0b513bb9fbe9b4cb3b9f1ad6660'),
                     ('test/alterdropcol.test', 35, '6a3f0c49fd0beba90c2cfdb27f8404e9684b20603f45496c3906718f1a666b0b')),
}
TOPICS = {'go': 'go-json', 'python': 'python-ast', 'typescript': 'ts-parser',
          'javascript': 'ts-parser', 'vue': 'ts-parser', 'sql': 'sqlite-alter'}
PROBES = {
    'html': '核实页面实际加载的资源，验证可见文本、键盘操作和异常状态。',
    'css': '在实际页面核对不同尺寸、对比度、层叠顺序和相邻组件。',
    'go': '核实包边界、错误与取消传播；序列化零值时比较实际键集和类型。',
    'python': '从真实导入入口调用旧签名；复测异常、重复调用与共享状态。',
    'javascript': '核对运行时输入、合法零值与迟到请求，实际观察界面。',
    'typescript': '执行项目类型检查，再用缺字段、空值和零验证运行时边界。',
    'vue': '检查属性、派生状态及模板绑定；切换后重开页面核对显示和写入。',
    'sql': '同方言含旧数据的副本上验证升级、失败回滚和退版逐行读回。',
    'configuration': '确认生效范围、默认值与回退，分别验证开启和关闭路径。',
    'joint': '同一份输入贯穿所有读写端，核对旧消费者、相邻正常和拒绝路径。',
}


def _reference(identity):
    repo, revision, source, test = PAIRS[identity]
    base = f'https://github.com/{repo}/blob/{revision}/'
    return dict(id=identity, source=f'{base}{source[0]}#L{source[1]}', test=f'{base}{test[0]}#L{test[1]}')


def agenda(result):
    codes = {f['code'] for f in result['findings']}
    names = {r['stack'] for r in result.get('coverage', [])}
    if any(code.startswith('SQL_') for code in codes):
        names.add('sql')
    stacks = sorted(names)
    if not stacks:
        return []
    cards = catalog()
    if len(set(stacks) - {'configuration'}) > 1:
        stacks.insert(0, 'joint')
    tasks = []
    for stack in stacks:
        references = [_reference(TOPICS[stack])] if stack in TOPICS else []
        # Thematic leads are optional. Do not treat a shared language as a recommendation.
        choices = [{'id': c['id'], 'topic': c['topic']} for c in cards if c['stack'] == stack]
        requires = ['contract', 'counterexample', 'neighbor', 'rejection', 'native']
        if stack not in PROBES:
            requires.append('upstream')
        if stack == 'joint':
            requires.extend(['old-consumer', 'independent-readback'])
        if stack == 'sql':
            requires.extend(['existing-rows', 'rollback'])
        prefixes = {'sql': 'SQL_', 'python': 'PY_', 'go': 'GO_', 'typescript': 'WEB_',
                    'vue': 'WEB_', 'javascript': 'WEB_', 'css': 'WEB_', 'html': 'WEB_'}
        triggers = sorted(code for code in codes if code.startswith(prefixes.get(stack, 'UNSUPPORTED_')))
        if 'GO_JSON_OMIT' in triggers or 'WEB_ZERO_FALLBACK' in triggers:
            requires.extend(['zero', 'null', 'missing', 'wire-type'])
        if 'PY_SIGNATURE' in triggers:
            requires.append('previous-call-shape')
        probe = PROBES.get(stack, '辨认实际工具链，核对官方实现和回归测试；用原生工具及相邻反例补证。')
        tasks.append(dict(stack=stack, subject=result['subject'], state='pending', requires=requires,
                          probe=probe, references=references, topics=choices, triggers=triggers))
    return tasks


def verify_pair(pair, fetch):
    repo, revision, *targets = pair
    for name, line, expected in targets:
        raw = fetch(repo, revision, name)
        if not raw:
            return 'unavailable'
        if hashlib.sha256(raw).hexdigest() != expected or len(raw.splitlines()) < line:
            return 'changed'
    return 'matched'


def _read(repo, revision, name):
    import github
    try:
        proc = subprocess.run([github._executable(), 'api', '--hostname', 'github.com', '--method', 'GET',
                               '-H', 'Accept: application/vnd.github.raw+json',
                               f'repos/{repo}/contents/{name}?ref={revision}'],
                              cwd='/', env=github._environment(), stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15, check=True)
        return proc.stdout if len(proc.stdout) <= 1024 * 1024 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def study(result):
    identifiers = {r['id'] for task in result['reviewTasks'] for r in task['references']}
    rows = [dict(id=key, status=verify_pair(PAIRS[key], _read)) for key in sorted(identifiers)]
    result['study'] = rows
    if not rows or any(row['status'] != 'matched' for row in rows):
        result['findings'].append(dict(code='REFERENCE_UNVERIFIED', level='gap'))
