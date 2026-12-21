---
title: 从源码找出共享字段、表和接口的关联页面
category: runbook
tags: [scope, surface, evidence]
---
# 从变更文件找关联页面

在受信工具目录执行，传入已获准读取、静止且脱敏的源码快照。不导入被审项目，不启动构建或测试，不写入登记表。

```sh
python3 -IB skills/quality-first/scripts/discover.py /review/candidate card.kt
python3 -IB skills/quality-first/scripts/discover.py /review/candidate card.kt ui/home.vue --baseline /review/previous
```

变更参数是一个或多个相对项目根的文件名，不是目录或通配符。改名时同时传旧、新文件名。基线应由审查方独立固定，放在候选树外；工具不验证其来源。两份快照按相对路径合并键，保留删除的文件和旧键。省略基线时 `baseline:false`，无法从现存源码找回已删关联。

## 核对输出

完整 Skill 还会用 `relations` 逐版列出明确导入和候选引用；支持部分 Java、Kotlin、Swift 类型或接收者关系。`limitations` 记录不完整的语言分析。不要把两版合并键构成的 `affected` 当作同一版本的因果路径。只复制脚本、不含关系解析器时仅有原来的字面量范围。

- `changed` 和 `features` 用相对文件名标识候选功能。`field:` 是字段或存储键，`table:` 是转小写后的表名，`path:` 是以 `/` 开头的接口字面量。字段和路径保留大小写。
- `evidence` 按 `source` 区分 `candidate` 与 `baseline`；`file`、从 1 起算的 `line`、`key` 和 `access` 定位候选读写。声明、序列化映射和路由注册默认按读取线索处理，不能据此判定唯一写入者。
- `affected` 按同键双向传递，包含变更本身。例如 `card.kt` 写 `meal`，`plan.java` 读 `meal` 并写 `goal`，`ui/home.vue` 和 `coach.py` 都读 `goal`，则四者均需核对；只读 `avatar` 的文件不在此集合。
- 退出 0、`CANDIDATES` 仅表示生成候选。退出 2、`UNVERIFIED` 时先看 `unknown`，例如变更未映射、动态调用、文件不可读或超限。部分候选仍可供排查。两种状态均为 `authorized:false`、`complete:false`；没有报告未知项不等于找齐关联。

结合真实入口、状态所有者和受保护的历史清单逐一复核。只把核实后的 `changed`、`features` 合入独立维护的[跨层实测计划](surfaces.md)，按业务场景统一文件与用例标识。不要把整份输出直接交给 `surface.py`，也不要用候选结果删减必测项或生成预期值。

## 范围限制

适用于支持 `os.fwalk` 的 Unix 主机和 Python 3.11+。按目录、后缀和文件名过滤常见测试、依赖、隐藏目录与构建产物，不跟随树内符号链接。只读不超过 1 MiB 的 UTF-8 普通源码。计划标识须满足 `boundary.names` 的 ASCII 字符、120 字符和列表 2048 项限制。

仅做词法匹配：Java/Kotlin `optDouble`、`get`、`put` 等，SQLite 常见表操作、Room 表/列注解和查询，JS/TS/Vue 属性、存储和请求，Go JSON 标签及路由，Swift `forKey:`、Python 字典及常见下标操作。不能可靠区分同名异义、动态 SQL、别名、反射、计算路径、生成代码或复合表达式；还可能漏掉未支持语言、无字面量的调用方。必须按实际项目补查。输出可能包含内部字段名与路径，仅在受控环境查看。
