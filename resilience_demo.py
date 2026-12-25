"""离线反证：用打印队列演练保护与恢复。时间、费用与授权只在样例内生效。

迁移时先替换范围依据、值班期限和允许的核实动作，再从收件方检查结果。
时间推进不发业务；磁盘只保存限制，每次派发和结算都重新打开它。
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4


class Queue:
    def __init__(self, path, fault):
        self.path, self.fault = path, fault
        self.received, self.alerts, self.checks = [], [], []
        self.unconfirmed, self.inbox = [], []
        if not path.exists():
            self.save({})

    def read(self):
        return json.loads(self.path.read_text())

    def save(self, holds):
        self.path.write_text(json.dumps(holds))

    def reject(self, scope='desk', owner='A', version=1, credential=1):
        holds = self.read()
        # A new refusal must have its own identity even after the old one was
        # cleared, or an outstanding reply could clear its replacement.
        holds[scope] = [owner, version, uuid4().hex, credential]
        self.save(holds)

    def rotate(self, scope):
        holds = self.read()
        holds[scope][3] += 1
        self.save(holds)

    def print_job(self, job, route='desk', *, ack=True):
        # desk 与 alternate 共用纸张；outside 属另一间工坊。desk 自身也可能故障。
        holds = self.read()
        if route in holds or (holds and self.fault == 'global'):
            return
        if route != 'outside':
            if 'unknown' in holds and self.fault != 'assume-independent':
                return
            if 'paper' in holds and not (route == 'alternate' and self.fault == 'bypass'):
                return
        self.received.append(job)
        if not ack:
            self.unconfirmed.append(job)

    def dispatch(self, source, scope, *, permitted, answer):
        if not permitted and self.fault != 'skip-consent':
            return None
        ticket = self.read()[scope]
        self.checks.append([source, answer])  # 合成收件端：每次实收计一笔，拒绝也计费
        return scope, ticket, answer

    def settle(self, reply):
        if reply is None:
            return
        scope, ticket, ok = reply
        holds = self.read()
        current = holds.get(scope)
        ignored = {'ignore-generation': 2, 'ignore-credential': 3}.get(self.fault)
        if ignored is not None and current:
            ticket[ignored] = current[ignored]  # 故障：以当前值替代派发时的值
        if ok and (current == ticket or self.fault == 'trust-late'):
            del holds[scope]
            if self.fault != 'memory-only':
                self.save(holds)
            if self.fault == 'retry-all':
                for job in self.unconfirmed:
                    self.print_job(job)

    def tick(self, now, scope, permitted=False):
        if self.fault == 'traffic-only' or scope not in self.read():
            return
        if now == 5 and scope != 'unknown':
            self.settle(self.dispatch('timer', scope, permitted=permitted, answer=True))
        if now == 8:
            self.alerts.append(now)
            action = 'trace-scope' if scope == 'unknown' else 'manual'
            self.inbox.append(dict(to='print-duty', owner=self.read()[scope][0], scope=scope,
                                   due=8, action=action))


def isolation(q):
    q.reject()
    q.print_job('blocked')
    q.print_job('independent', 'alternate')
    q.reject('unknown')
    q.print_job('uncertain', 'alternate')
    q.print_job('outside', 'outside')
    for now in range(9):
        q.tick(now, 'unknown')
    return dict(alerts=q.alerts, inbox=q.inbox)


def wake(q):
    q.reject()
    q.dispatch('manual', 'desk', permitted=False, answer=True)
    manual_unapproved = len(q.checks)
    for now in range(9):
        q.tick(now, 'desk')
    idle = dict(jobs=len(q.received), alerts=q.alerts.copy(), charges=len(q.checks))
    for notice in q.inbox:  # 值班人按收件指向的入口和对象核实；首次被拒，不得当成功。
        for ok, job in [(False, 'after-denial'), (True, 'after-manual')]:
            q.settle(q.dispatch(notice['action'], notice['scope'], permitted=True, answer=ok))
            q.print_job(job)
    q.reject(version=2)
    prior = len(q.checks)
    for now in range(5):
        q.tick(now, 'desk', permitted=True)
    before_due = len(q.checks) - prior
    q.tick(5, 'desk', permitted=True)
    q.print_job('after-timer')
    return dict(idle=idle, checks=q.checks, before_due=before_due, manual_unapproved=manual_unapproved,
                inbox=q.inbox)


def recovery(q):
    old_session = q.print_job
    old_session('before')
    q.reject()
    held = []
    for owner in ('A', 'B'):
        pending = q.dispatch('manual', 'desk', permitted=True, answer=True)
        q.reject(owner=owner, version=2)  # 新拒绝，分别伴随版本变更和主体变更。
        q.settle(pending)
        readback = q.read()
        held.append('desk' in readback)
        old_session('late')
        if 'desk' not in q.read():  # 故障对照已泄漏，重新设限以继续下一项
            q.reject(owner=owner, version=2)
    q.reject('paper', owner='B', version=2)  # 同身份同版本，范围不同
    q.settle(q.dispatch('manual', 'desk', permitted=True, answer=True))
    held.append('paper' in q.read())
    old_session('overlap')
    q.settle(q.dispatch('manual', 'paper', permitted=True, answer=False))
    held.append('paper' in q.read())
    q.settle(q.dispatch('manual', 'paper', permitted=True, answer=True))
    held.append(bool(q.read()))
    old_session('old-session')
    q.print_job('outside', 'outside')
    return dict(held=held, readback={scope: row[:2] for scope, row in readback.items()})


def shared(q):
    q.print_job('lost-ack', ack=False)  # 收到任务后丢失回执；本轮没有重发许可
    q.reject('paper')
    q.print_job('primary')
    q.print_job('alternate', 'alternate')
    q.print_job('outside', 'outside')
    q.settle(q.dispatch('manual', 'paper', permitted=True, answer=True))
    q.print_job('new-job', 'alternate')
    return dict(unconfirmed=q.unconfirmed)


# 独立的预期记录：错误版必须破坏指定观察项，而非碰到任意异常就算抓住。
CASES = {
    'QF-01': (isolation, 'global', 'assume-independent', 'received'),
    'QF-02': (wake, 'traffic-only', 'skip-consent', 'idle'),
    'QF-03': (recovery, 'trust-late', 'memory-only', 'held'),
    'QF-04': (shared, 'bypass', 'retry-all', 'received'),
}

EXPECTED = {
    'QF-01': dict(received=['independent', 'outside'], alerts=[8],
                  inbox=[dict(to='print-duty', owner='A', scope='unknown', due=8, action='trace-scope')]),
    'QF-02': dict(received=['after-manual', 'after-timer'], idle=dict(jobs=0, alerts=[8], charges=0),
                  before_due=0, manual_unapproved=0,
                  inbox=[dict(to='print-duty', owner='A', scope='desk', due=8, action='manual')],
                  checks=[['manual', False], ['manual', True], ['timer', True]]),
    'QF-03': dict(received=['before', 'old-session', 'outside'], held=[True, True, True, True, False],
                  readback={'desk': ['B', 2]}),
    'QF-04': dict(received=['lost-ack', 'outside', 'new-job'], unconfirmed=['lost-ack']),
}


def exercise(case):
    scenario, broken, opposite, signal = CASES[case]
    expected = EXPECTED[case]
    results = {}
    for variant, fault in [('broken', broken), ('fixed', None), ('overcorrected', opposite)]:
        with TemporaryDirectory() as tmp:
            q = Queue(Path(tmp) / 'holds.json', fault)
            observed = dict(scenario(q), received=q.received)
            if expected.keys() != observed.keys():
                raise AssertionError((case, 'missing rule or observation'))
            violations = [key for key in expected if observed[key] != expected[key]]
            if (fault is None and violations) or (fault and signal not in violations):
                raise AssertionError((case, variant, observed))
            results[variant] = dict(observed, violations=violations)
    return results


def legacy_reader(path, fault):
    """新解释器模拟只认 [主体, 版本] 的旧读者；遇到未知格式停办并保留原件。"""
    class LegacyQueue(Queue):
        def read(self):
            rows = super().read()
            if self.fault == 'skip':
                return {k: v for k, v in rows.items() if len(v) == 2}
            return rows

    known = LegacyQueue(Path(path).with_name('known.json'), fault)
    known.save({'desk': ['A', 1]})  # 旧读者支持的历史记录
    known.print_job('neighbor', 'alternate')
    known.print_job('blocked')
    old = LegacyQueue(Path(path), fault)
    if any(len(row) != 2 for row in old.read().values()):
        if fault == 'erase':
            old.save({})
        return known.received
    old.print_job('rollback')
    return known.received + old.received


def reopen(q):
    q.reject()
    retained = []
    for update in (q.reject, q.rotate):
        reply = q.dispatch('manual', 'desk', permitted=True, answer=True)
        update('desk')
        current = q.read()
        reader = Queue(q.path, q.fault)
        reader.settle(reply)
        retained.append(q.read() == current)
        if not retained[-1]:
            q.save(current)  # 隔离下一项，不让前一项意外放行掩盖它

    original = q.path.read_bytes()
    code = ("import json, runpy, sys; read = runpy.run_path(sys.argv[1])['legacy_reader']; "
            "print(json.dumps(read(sys.argv[2], sys.argv[3])))")
    child = subprocess.run([sys.executable, '-IB', '-c', code, __file__, q.path, q.fault],
                           capture_output=True, check=True, timeout=5)
    preserved = q.path.read_bytes() == original
    if preserved:
        fresh = Queue(q.path, q.fault)
        fresh.settle(fresh.dispatch('manual', 'desk', permitted=True, answer=True))
    q.print_job('resumed')
    return dict(rejected_again=retained[0], rotated=retained[1], preserved=preserved,
                legacy_received=json.loads(child.stdout), received=q.received)


def persistence(reverse=False):
    expected = dict(rejected_again=True, rotated=True, preserved=True, legacy_received=['neighbor'], received=['resumed'])
    results = {}
    variants = [('fixed', None), ('ignore-generation', 'rejected_again'), ('ignore-credential', 'rotated'),
                ('erase', 'preserved'), ('skip', 'legacy_received'), ('never-clear', 'received')]
    for fault, key in reversed(variants) if reverse else variants:
        with TemporaryDirectory() as tmp:
            mode = 'memory-only' if fault == 'never-clear' else fault
            results[fault] = reopen(Queue(Path(tmp) / 'holds.json', mode))
        differences = {k for k in expected if results[fault][k] != expected[k]}
        if differences != ({key} if key else set()):
            raise AssertionError((fault, results[fault]))
    return results


if __name__ == '__main__':
    argparse.ArgumentParser(description=__doc__).parse_args()
    ids = ('QF-01', 'QF-02', 'QF-03', 'QF-04')
    rounds = [{case: exercise(case) for case in order} for order in (ids, reversed(ids))]
    first, second = persistence(), persistence(reverse=True)
    if rounds[0] != rounds[1] or first != second:
        raise AssertionError('order-dependent receipts')
    print(json.dumps(dict(synthetic=True, authorized=False, executed=False, advisory=True, rounds=rounds,
                          persistence=first, persistenceReverse=second,
                          untested=['真实服务、权限与计费', '多进程争用、进程崩溃与实际旧版部署', '真实定时器与通知投递']),
                     ensure_ascii=False))
