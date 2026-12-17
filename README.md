# Quality First

[![CI](https://github.com/Junliu1066/quality-first/actions/workflows/quality.yml/badge.svg)](https://github.com/Junliu1066/quality-first/actions/workflows/quality.yml) · [English](README.en.md) · [下载发行包](https://github.com/Junliu1066/quality-first/releases/latest) · [MIT](LICENSE)

**让写代码的 AI 给出可以推翻自己结论的例子。让测试来判断。**

一个复核 Skill、一组写前知识卡、一个离线 Python 检查器。换模型也能沿用同一份业务样例和架构规则。无需模型密钥、联网服务或第三方 Python 包。

## v0.2.0 · 找到值得借鉴的代码

[15 个标杆模块](skills/quality-first/references/catalog.md) · [四层对照标准](skills/quality-first/references/baseline.md) · [项目记忆](skills/quality-first/references/memory.md) · [分批重构](skills/quality-first/references/governance.md)

```sh
python3 -IB skills/quality-first/scripts/benchmark.py match --stack vue --topic state
python3 -IB skills/quality-first/scripts/benchmark.py match --project examples/shop --topic transaction
```

命令返回固定版本的源码、测试、变更记录、适用模式和反例。匹配只提供线索，不认证整个仓库。`compare` 检查对照材料，`delta` 对比新旧依赖图；只有主动调用 `watch` 才会通过 GitHub CLI 查询公开上游。项目记忆需显式调用，保存在本机，不能替你批准合并。升级预览版前保留旧工具和数据库；检查环境变更需要复核，不自动迁移。下载 [Skill](https://github.com/Junliu1066/quality-first/releases/download/v0.2.0/quality-first-skill-v0.2.0.zip) 或 [9 篇知识库指南](https://github.com/Junliu1066/quality-first/releases/download/v0.2.0/quality-first-v0.2.0.uma-knowledge.json)。

## 先看它如何拦下一次改动

```sh
git clone https://github.com/Junliu1066/quality-first.git
cd quality-first
python3 -IB demo.py
```

使用 Python 3.11+。演示在临时目录生成一个错误版本，再换回修复版，执行同一组检查。它不会修改你的 Git 配置。

```text
Broken       BLOCK
  architecture: ui -> helper -> store
  writers: render:5, click:8
  lint no-mutable-default
  business unit-price, twelve-items
  regression zero-int, reject-boolean, reject-negative
Repaired     LOCAL_PASS
  lint 3 passed
  business 3 passed
  regression 4 passed
Edited       STALE
Empty suite  UNVERIFIED
```

|看似无害的改动|为什么拦截|
|---|---|
|页面通过一个工具函数写存储|依赖图里仍然存在未经服务层的路径。另一条合法路径不能抵消它。|
|点击事件直接清空总额|显示逻辑和事件处理器都在改同一个字段。修复后，点击只委托给 `render`。|
|每件 100 分，只有 12 件时优惠|没有这条业务规则。正常的 11、13 件不暴露问题，12 件返回 1100 而非 1200。|
|零件数仍显示 0|显示相同，但实际返回的是字符串而非整数。|

## 按需使用

1. **写前** · [确认用户真正要的结果](skills/quality-first/references/business.md)，[决定代码和状态归属](skills/quality-first/references/architecture.md)。可直接阅读 Markdown，也可从 Releases 下载 `.uma-knowledge.json`，导入支持该格式的知识库。它只包含公开通用卡片。
2. **写后** · 把整个 [quality-first](skills/quality-first) 目录复制到支持 Agent Skills 的客户端技能目录。没有自动加载功能时，将 [SKILL.md](skills/quality-first/SKILL.md) 指给助手。它不安装 Hook，不自动请求付费模型。
3. **验证** · 先读[适用范围、适配器协议和信任边界](skills/quality-first/references/offline.md)，再对审核过的示例运行下列命令。演示程序成功只表示四种结果符合预期；实际门禁请使用 `check.py` 的本次退出码。

```sh
python3 -IB skills/quality-first/scripts/check.py examples/shop --policy examples/policy.json --trusted-adapter examples/adapter.py
python3 -IB verify.py
```

推荐直接对助手说：

> 复核这次改动。先找一条能推翻实现的业务反例，再查有没有绕过模块边界或在不同入口重复写状态。运行已有测试并给我最小复现、正常对照和未验证项。不替我批准合并。

## 接到自己的项目

- **不同技术栈**：Skill 与知识卡通用；[路径检查器](skills/quality-first/scripts/boundary.py)接受受信依赖图。自动源码分析只覆盖受限的扁平 Python 目录。示例的三条风格检查不能替代项目自己的 lint、格式和类型检查。
- **受信项目**：在候选目录之外维护[规则](examples/policy.json)和[测试适配器](examples/adapter.py)。先拿一个已知错误和一个邻接正常版本验证适配器，确认规则确实会失败。保护测试清单，禁止被检查的改动自行批准规则变更。
- **PR**：本仓库的 [CI](.github/workflows/quality.yml) 验证工具本身。你的仓库需另外配置受保护的工作流、必需状态检查、最新合并组合重测和独立审查，限制可修改工作流的人。只有仓库规则能约束合并；本工具不阻止创建 PR，不能保证零缺陷。
- **安全**：静态脚本不执行候选，集成检查会执行受信适配器，示例适配器会导入候选。不要直接在有密钥或重要文件的机器上运行不可信改动。请使用独立、临时、无凭据的隔离环境。`LOCAL_PASS` 从来不是发布许可。

## 贡献

每个改动只解决一个问题。请附失败前例、修复后结果、应保持不变的邻接行为。新增测试同时提交 `cases.txt` 的具名差异；不得用替换、跳过或缩小清单消除失败。提交前执行 `python3 -IB verify.py` 和 `python3 -IB demo.py`。回退时恢复同一发行版的完整技能与规则并重新验证，不沿用旧指纹。