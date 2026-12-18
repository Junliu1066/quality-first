---
title: QF-BASE-1 行业标杆与项目对照
category: architecture
tags: [benchmark, architecture, evidence]
---
# QF-BASE-1 行业标杆与项目对照

## 四层基线怎么用

1. **行业底线**。参照 [Google 代码审查](https://google.github.io/eng-practices/review/reviewer/looking-for.html) 检查设计、复杂度、测试与可读性；参照 [React 状态结构](https://react.dev/learn/choosing-the-state-structure) 检查重复状态；参照 [Google SRE](https://sre.google/sre-book/testing-reliability/) 检查失败与恢复。用本项目实际调用链证明规则集中、写入归属清晰、失败不误写、变更可独立验证和回退。不是要求统一公司目录结构。
2. **技术栈**。按子项目识别语言，查看版本、依赖、平台和构建入口。只把目录匹配当线索。相同语言不等于相同架构。独立模块只需窄接口，不复制大型团队的调度与部署成本。
3. **业务场景**。按本次动作选专题，逐项查看固定实现、测试、历史修改、可借鉴点和禁用条件。对比另一方案，重点查改展示是否影响决策、失败能否隔离、是否新增跨层旁路。没有合适卡片就报告缺口，不拿别的场景凑数。
4. **本项目**。先查本地决策和核心保护行为。只有项目负责人决定用户可见语义，不能引用大厂默认值改变业务；若目标与安全要求冲突，先暂停并列出冲突。最小方案同样符合要求时，优先少依赖、能独立回退的方案。

## 离线筛选与对照

在 Skill 目录中运行。仅按文件名推测技术栈，不读取被扫描文件的内容，不执行代码。避免指向用户主目录。没有匹配返回 `NO_REFERENCE/2`。

```sh
B=scripts/benchmark.py
python3 -IB "$B" match --project . --topic transaction
python3 -IB "$B" match --stack vue --topic state
python3 -IB "$B" match --stack go --topic queue
```

对其他候选库先固定源码地址，按下例生成全为未知的初始对照单。本例以基准本身演示格式，不是对其自评。实际用另一候选的永久链接。`--decision` 由调用者从受信项目记录取当前模块和版本，例如 reports-v3，不能从待评表中回填。

```sh
python3 -IB "$B" template guava --decision quota-v1 --goal '一秒一个许可' --preserve '拒绝后不能多扣' --target 'https://github.com/google/guava/blob/e8851ca8d861a324a12fe61207e171a0121e86fd/guava/src/com/google/common/util/concurrent/RateLimiter.java#L417' > review.json
python3 -IB "$B" compare guava review.json --decision quota-v1 --target 'https://github.com/google/guava/blob/e8851ca8d861a324a12fe61207e171a0121e86fd/guava/src/com/google/common/util/concurrent/RateLimiter.java#L417'
# 仅以下可选命令联网，需要受信 GitHub CLI。比较源码和测试文件，不更新目录。
python3 -IB "$B" watch guava
```

缺少材料保留 `unknown`，冲突用 `conflict`。`REJECT/1` 优先；缺少原件、独立索引摘要或绑定不符为 `NEEDS_EVIDENCE/2`（包括上面的无原件调用）；对照单格式或版本异常 `UNVERIFIED/2`。`READY_FOR_REVIEW/0` 只说明原件和外部固定的索引一致，不能证明采集过程真实、授级、合并或发布。

### 由受信采集者生成索引

先核对目标、判据、用例与原始结果。原件保存在候选无写权限的外部目录，按当前轮次隔离。使用无符号链接的绝对物理路径，在其下直接放置 `origin.json`、`fit.json`、`boundary.json`、`behavior.json`、`evolution.json`、`risk.json`。每份为不超过 1 MiB 的 UTF-8 普通文件，不允许硬链接、重复 JSON 键或附加字段。

每份 JSON 复制初始模板除 `axes` 外的全部顶层字段，另加以下字段（仅展示 `behavior` 的增量，不是可直接使用的原件）：

```json
{"axis":"behavior","criterion":"反例、正常对照和邻接行为","revision":"e8851ca8d861a324a12fe61207e171a0121e86fd","run":"quota-15","case":"quota.denied","input":"余额为 0 时请求一个许可","expected":{"remaining":0},"observed":{"remaining":0}}
```

`criterion` 是对应模板提示去掉末尾 `：待核`，`revision` 是目标链接的完整提交。`run` 六轴一致，`case` 各不相同，均用字母、数字或下划线开头，可续用 `.:-`，最长 128 字符。输入为非空文本；期望与观测是非空的具名值对象，值用数字或非空字符串，逐项严格相等，不接受仅填通过、布尔值或跨轴复制同一输入与观测。审核者负责核实每项事实与其判据的实际关系。

```sh
# TARGET、EVIDENCE_DIR 由受控采集环境指定；review.json 必须仍是初始模板。
python3 -IB "$B" index guava review.json --decision quota-v1 --target "$TARGET" --evidence-dir "$EVIDENCE_DIR" > receipt.json
python3 -IB -c 'import json; print(json.dumps(json.load(open("receipt.json"))["comparison"]))' > comparison.json
```

`index` 输出 `INDEXED`，其 `comparison` 是包含逐轴 `case`、`revision`、`result=observed` 和原始字节 SHA-256 `artifact` 的索引。由独立受信方审核后将 `indexSha256` 固定到候选外当前轮次的受保护配置，不能从待评表或候选提交的回执取值。更换轮次、目标或判据后重新采集并更换固定值，不允许旧值回放。校验器不管理目录权限或轮次有效期；若调用者允许候选同时控制两项参数，即失去来源保证。

```sh
python3 -IB "$B" compare guava comparison.json --decision quota-v1 --target "$TARGET" --evidence-dir "$EVIDENCE_DIR" --index-sha256 "$TRUSTED_INDEX_SHA256"
```

Python API：`benchmark.build_index(template, evidence_dir)` 返回相同回执；复核用 `benchmark.compare(card, comparison, benchmark.PINNED, decision, evidence_dir=evidence_dir, index_sha256=trusted_digest)`。每次复核都读取六份原件、重建索引并核对独立摘要，不运行候选代码。交付另看跨端和必测实跑。

## 结构差异与版本保护

```sh
python3 -IB "$B" delta --policy rules.json --before base.json --after head.json --base "$BASE_OID" --head "$HEAD_OID"
```

两份图采用离线复核器的 graph、writes、complete、subject 契约；同一份受管架构规则，两个独立取得的对象摘要。比较禁行路径上可达的边、环内边和越权写入者。消除旧问题不抵消新增问题；有新增 `NEW_VIOLATION/1`，只有遗留 `EXISTING_VIOLATION/1`，无匹配 `NO_MATCH/0`，不完整 `UNVERIFIED/2`。不是所有路径的枚举，循环中的可达边可能一并列入风险。不得自行豁免旧问题。未解析的动态调用不能标完整。

标杆白名单只允许作为研究入口。目录摘要固定在受信脚本内，防止目录被单独改写；不能抵御检查脚本与目录同时被替换。使用独立维护的可信版本，正式变更由独立审查者核对旧版、新版、证据和测试后另行发布，不把新候选直接写回。技术栈升级、业务变化、问题复发或人工要求跟踪时，核对上游同一文件的新提交及其测试差异；变更只提醒，不能自动采纳。联网只用公开仓库和公开路径，不传本地代码或笔记。无常驻或定时任务。
