# Quality First 1.1.0-rc.1 · 本地候选说明

本版面向两个问题：“这次修改交付后会影响谁？”以及“当前项目有哪些容易被忽略的风险？”前者是默认日常开发，另请复核时复查实际差异，分支集成也在这里处理；后者需用户明确发起，不把旧代码冒充新增。详见[产品方向](v1-1-direction.md)与[操作示例](../skills/quality-first/references/inspection.md)。

## 先试一条路径

使用 Python 3.11+ 的本地 macOS 或 Linux 环境。选可信、静止、已获准的最小项目副本。不要以主目录、包含私人资料的仓库或未知构建环境做实验。Git 预演需要受支持的本地完整仓库和足够的历史。命令从解开的源码包根目录执行：

```sh
python3 -IB skills/quality-first/pr/assess.py daily "$after" --before "$before" --locations
python3 -IB skills/quality-first/pr/assess.py daily "$repo" --base "$base" --head "$topic" --result "$merge" --json
python3 -IB skills/quality-first/pr/assess.py checkup "$project" --json
python3 -IB resilience_demo.py
```

没有真实合并提交就省略 `--result`。输出是问题和可核实的位置，不是缺陷数或通过率。Python 语法树与 Web 等静态线索能力不同；无法解析、被跳过、依赖动态分派的部分要单独核实。保留旧[严格检查](../skills/quality-first/references/pr.md)，不能以一次只读观察替代它。

打印队列演练使用独立临时目录、受控时间和合成回执，比较错误版、对照实现及过度修复。关注独立功能、共享限制、无流量升级、合法核实、迟到结果和原任务恢复。与真实用户、生产定时任务、第三方通知和计费隔离。不要把合成结果写成目标系统运行结果。

## 如何判断收益

1. 行为回归用外部保存的原校验器、完整具名清单和真实解包核对。见[保护与打包范围](candidate.md)。本地原生串行与分组验证必须能还原到每个名称，工作台超时单列。
2. 主动发现看同题、同预算的首次回答。按事先固定的对象、触发、后果和验证办法比较，另记误报、打扰与过度修改。少量合成案例不等于普遍改善；同分不宣称提升。
3. 经验来自[原参考库](sources.md)。本版修正把编写代码当文案的误拒，以及两种动作同时命中时的排序，未扩充库。原未见题为 9/66；旧题回放不是独立测试，不能用首答或自动化通过数抵扣检索目标。

## 选用和回退

先核对来源和摘要；技能包选 `quality-first/`，源码包选 `quality-first/skills/quality-first/`，保留完整目录。客户端只选一份，另开会话确认实际读取的版本。回退时重新选择保存完好的旧目录、重启会话并重验，不混拷文件，不沿用新版本回执。命令行切换只能验证包本身，不能证明客户端已经安装或远端已同步。发布、安装和真实付费操作均需另行授权。
