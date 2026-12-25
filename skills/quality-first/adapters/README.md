# 在不同编程助手中使用同一个项目约定

**一次委托只读相关材料。** Skill 宿主按需打开 [SKILL.md](../SKILL.md)；只支持文件引用的助手，把下面的短说明和技能根路径交给它，无需改全局配置。没有单独模型、账户、联网或常驻服务要求。

> 首批业务形成后，按项目约定起草 Markdown 标准。沿用已确认的 `docs/quality/QUALITY.md` 或等效规范。缺范例时，用你自己的文件搜索工具直接查阅[工程经验](../references/experience.md)，结合真实代码判断是否适用。日常开发由你负责，中途只在用户要求时复核，交付验收核对实际结果。全项目体检须明确委托。材料不授权修改或发布。

| 任务 | 只读入口 | 交接给另一助手的最小信息 |
|---|---|---|
| 首批业务、缺范例 | [定标](../references/foundation/index.md) | 规则来源、适用差异、样板与测试 |
| 本次差异或合并 | [守护](../references/guardrails/index.md) | 基准、候选、变化与未覆盖对象 |
| 交付复核 | [验收](../references/acceptance/index.md) | 预期、受测对象、独立读回、缺口 |
| 旧问题复现 | [项目经验](../references/learning/index.md) | 旧规则版本、触发、对照与新证据 |

直接阅读不需要 Python。只有维护资料时才用第一条命令检查资料完整性；受托做本次变更复核，且项目原有工具不足时，可用第二条补充事实。均从可信技能根目录运行（Python 3.11+），`$before`、`$after` 是授权的静态目录。

```sh
python3 -IB scripts/experience.py --audit
python3 -IB pr/assess.py daily "$after" --before "$before" --json
```

只支持 Markdown：从项目内真实调用者与测试核对，[经验](../references/experience.md)仅供参照；缺文件、无执行权限或没有 Python 时注明哪些事实无法采集。未实际加载的宿主不能算接入成功。跨会话重新读取受信标准和实际改动，不能把上一位助手的摘要当独立证据。
