# 项目经验：只复评被新证据影响的规则

复发先核对同一对象、触发、后果与历史反例。优先复用规范与回归；获准后由宿主按需维护[项目笔记](../PROJECT-NOTES.md)，不要求数据库。未获准只在本轮讨论。已启用[旧版项目记忆](../memory.md)的项目保留原保护和版本边界。私有资料不进入公共库。

从[经验来源](../learning.md)提炼「来源版本、适用、排除、错误案例、正确对照、原业务恢复、失效条件」。参考资料只是候选，模型判断不产生授权。对比新旧规则在同题上的漏报、误报和关键保护；范围变化、来源失效或出现反例时局部复评，保留历史与回退依据。改项目正式标准须交用户审核，不能改原断言来消除失败。

## 由助手按实际风险选反例

直接读[二十类风险与来源](risks.json)的触发、影响、正确对照和验证动作。例如迁移时对照 M13，查授权和告警实际去向。E0 单次线索，E1 可追溯案例，E2 有条件复现，E3 多次同题对照，E4 跨项目持续验证。现有 `profiles` 仅为 E1 来源索引，不能据此认定某模型有稳定缺陷。记录特定模型缺陷须附精确版本、宿主、任务、复现输入、实际差异、正确对照与可查来源，排除工具和环境差异。仅同条件 E3/E4 可供助手调整检查顺序；不自动画像、选模型或改变验收条件。条件变化回到通用卡。

2026-12-25 资料核读：OpenAI 内部两例是局部要求误用、迁移删监控；Anthropic 指南的 Opus 4.5/4.6 提醒未指定宿主。Cloudflare 网关事故只作系统机制参照，未归因于模型。Gemini CLI #18840、Qwen Code #22345 是宿主级回滚，不能推断模型作者或模型倾向。`oes` 表 6 比较了 GPT-5.4、GLM 5、Qwen3-Coder-Next、MiniMax M2.5、DeepSeek V3.2 等在指定 SWE-bench 条件下的提示差异：补丁变小不等于任务更正确。`residue` 的 Copilot CLI 研究中 Gemini 3.8 的观察限定于该样本与判据；Kimi K3 与人工结果差异不显著，不给负面标签。模型版本升级、宿主变化或反例出现时重新核实。无可信材料的模型仅用通用经验。

## 规则复评与回退

复发、版本变化或来源冲突时再核对相关材料。合并重复笔记时保留旧编号、不同例外和原反证。外部材料不能直接启用规则。

### 仅供已有固定历史和回放工具的项目

维护者独立保管每个项目或公共库自己的 `scope`、来源和模型版本指纹以及获批变更历史。`python3 -IB scripts/evolution.py --history "$history" --history-pin "$old_pin" --current "$current" --current-pin "$now_pin"` 仅读取分别从受信渠道获得的两份固定材料。输出是回放建议，不能改项目正式规则。当前文件形如 `{"scope":"projectA","sources":{"spec":"来源材料原件 SHA-256"}}`；历史示例（占位摘要需替换）：

```json
{"scope":"projectA","rules":{"B01":{"base":"v1","sources":{"spec":"原始 SHA-256"},"events":[
  {"action":"propose","version":"v2","reason":"miss"},
  {"action":"compare","before":"v1","after":"v2","expected":{"fault":"critical","neighbor":"normal","missing":"unknown"},"old":{"fault":"clear","neighbor":"clear","missing":"gap"},"new":{"fault":"block","neighbor":"clear","missing":"gap"}}
]}}}
```

`reason` 取 incident、miss、falsePositive、recurrence、source、model、merge。对照的结论必须来自相同输入和独立执行留证；脚本只比较所给记录，不运行规则。`critical`/`fault` 应阻断，`normal` 应通过，`unknown` 应缺证；测试缺失、无改善、原有保护回退和新增误阻均不应自动激活。进入 `review` 后由独立审核人核原件；只有确认后才在受保护历史追加 `{"action":"activate","version":"v2","approval":"审批原件 SHA-256"}`。同形动作 `recheck`、`retire` 和 `rollback` 指明要复评、退役或退回的当前版本。来源变更触发局部复评，选中旧版本不等于允许放行。摘要只标识原件，不能证明签发人。
