---
title: 高风险业务的故障对照与真实复测
category: runbook
tags: [quality-first, regression, mutation, evidence]
---
# 先证明测试能抓住指定错误

**可直接使用项目自己的测试。** 本页的三轮对照是高风险行为的最低要求，不强制某个工具。每条规则单独验；确定正确金额、权限和业务时区仍由用户约定决定。缺少规则不从旧代码倒推。

1. **锁定条件**：从可信需求记录规则、单位、前置条件、受测制品、测试版本、清单和预期。选择目标动作、会被错误修复误伤的邻近成功动作、必须拒绝或维持不变的负向动作。三组输入要有实质差异。先写出错版应在哪个业务键、字段、类型、值或写入次数上错。
2. **看见指定失败**：使用相同测试运行已知故障版；没有旧实现时，只在获准的一次性副本改变一条决定行为的条件。不能变更测试、预期值或跳过规则。故障版必须只触发事先指定的差异；环境错误、缺字段、超时、错误用例失败以及无行为变化的等价变体不算。错因不符先定位，不靠重跑凑结果。
3. **两次独立验证当前版**：重置隔离初态，固定输入和调度；每次都核对目标、相邻、负向动作及全部禁止副作用。新建进程或独立事务，核对读回结果。第一轮已经失败就阻断，不用后续成功替代。未知是否已写入时先查证，禁止盲目重放真实写操作。
4. **合并证据**：同一候选版本上再看工程规则、完整回归、历史失败、适用平台和独立审查。不同构建的局部绿灯不能拼成一份通过报告。规则或夹具改变时重跑三轮。保留反证对应的测试及变更依据，不自动覆盖历史清单。

## 一个练习：重复请求只记一次

在完整源码根目录运行 `python3 -IB proof_demo.py`，无需模型、网络或第三方库。已审 SQL 写入临时文件，另一个 SQLite 只读连接查看提交结果。故障版同一请求记成两笔 600 分，正确版为一笔 300 分；另一租户同名请求仍写一笔 400 分；未授权请求为零笔。再看两个应阻断的候选（无权写入、按请求号跨租户误去重）和两个不能证明测试有效的故障版（错因不对、仅多换行）。这是**顺序重试**演示，不证明并发下的原子性，不是生产扣款或通用 SQL 执行器。

## 可选工具：单文件制品与可信观测器

从 Skill 目录执行。只支持经审查的单文件输入；其他项目用上述原生对照流程。示例只说明格式，三个摘要必须由独立审查方替换。计划文件自己的 SHA-256 另由受保护的来源提供。不得从候选分支读取自批的计划、预期或观测器。

```json
{
  "rule": "ORDER-1",
  "observer": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "fault": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "candidate": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
  "cases": {
    "retry": {"role":"target", "input":{"tenant":"A","request":"R","cents":300,"attempts":2,"member":true}, "expect":{"amountCents":300,"rows":1,"firstRows":1,"foreignWrites":0}, "fault":{"amountCents":600,"rows":2}},
    "neighbor": {"role":"neighbor", "input":{"tenant":"B","request":"R","cents":400,"attempts":1,"member":true}, "expect":{"rows":1,"amountCents":400,"firstRows":1,"foreignWrites":0}},
    "denied": {"role":"negative", "input":{"tenant":"A","request":"D","cents":500,"attempts":1,"member":false}, "expect":{"rows":0,"amountCents":0,"firstRows":0,"foreignWrites":0}}
  }
}
```

```sh
python3 -IB scripts/prove.py PLAN.json OBSERVER.py FAULT_BUILD CURRENT_BUILD \
  --managed --plan-sha256 "$PROTECTED_PLAN_SHA256"
```

- 四个文件必须分别为独立、静止的常规文件。Python 3.11+。只在**已授权、隔离、禁网、无秘密、有限资源**的受管环境使用。`--managed` 是操作者确认，不会创建安全沙箱。强制只读挂载输入，隔离进程组与外部副作用。未审代码禁止运行。
- 计划最多 1 MiB，`cases` 含 3–128 个不同输入，三类角色缺一不可。每个 `input`、`expect`、`fault` 是 1–128 个键的扁平对象，值用整数、布尔、字符串或 null，金额使用最小单位整数。只有 target 需要 `fault`，只列应变化的字段及错误值；其他项与 `expect` 一致。不要传 `status`、`passed` 等结论代替观测。字段名不证明字段真实语义。
- 工具为每轮创建新目录，以同一 Python `-ISB` 启动同一个观测器。标准输入是 `{"run":"本轮随机值","inputs":{"用例名":{"参数":"值"}},"artifact":"本轮制品副本的绝对路径"}`。不发送期望、角色或故障值。独立读回业务记录，**用实际读取的制品字节求摘要**。限 30 秒，退出 0，标准输出仅含 UTF-8 JSON `{"run":"原轮次","subject":"实际制品 SHA-256","observed":{"用例名":{"字段":实际值}}}`，最多 1 MiB。用例和字段必须齐全，类型严格比较，`true` 不等于 `1`。按清单逐例观测，不得以合成成功值填空。
- `DISCRIMINATES/0`：指定的差异在故障版准确出现、两次当前版本均与规则一致。`BLOCK/1`：当前版本的有效观测违反预期。`UNVERIFIED/2`：输入无效、错因不符、执行失败或证据不完整。`STALE/3`：固定摘要不符或检查期间发现版本变化。所有结论都不是审批。有效回执包含轮次、退出码、原始输出 Base64、摘要及实际差异；原件仅本地保管，Base64 不是脱敏。

示例按计划顺序操作，`firstRows` 核对首次提交，`foreignWrites` 对照每次提交前后其他键的行差异，连空键也核查；不统计单条语句内抵消的变化。受信观测器及其环境是边界：本工具不验证业务规则真伪，不能认证观测器来源、识别所有伪造或证明缺陷只改了一处。必须独立查看故障差异、真实动作和底稿。`DISCRIMINATES` 只证明这一条观测契约有区分力，不证明项目已有的每个测试有效，不替代[跨端验收](surfaces.md)。
