# 解耦成本先行组 · qf-quality/1

只离线核对 12 题 × 3 组的封存记录，不运行模型、技能或题目，不写文件。旧评测仍用 `paired.py` 与 `trial_receipts.py`，不要转换旧记录。需 Python 3.11+。

```sh
python3 -IB quality_trial.py "$PLAN" "$RECEIPTS" \
  --plan-sha256 "$PLAN_PIN" --receipts-sha256 "$RECEIPTS_PIN"
```

**谁固定什么。** 试点须另获授权。出题方先在隔离区封存任务、初态、变更、应答脚本、判据、评分器、版本和轮换表，独立保管计划原始字节的 SHA-256。采集方按表每题每组开新会话，核对实际加载与未加载证据、计量、首答和修订，不补跑替换。匿名评审对照机测与原件判分，争议由另一人复判；独立保管者核对后另外锁定整份回执的 SHA-256。两枚摘要从受保护渠道提供，不能由候选临时对自己的输入计算。计划和回执都只含元数据，每份最多 4 MiB，UTF-8 JSON，无重复键。真实会话、题面、答卷和运行原件不入仓、不进入此工具。

## 本地查看合成输入

以下仅从仓库测试夹具生成**内存中的格式样例**，不代表真实封存、判分或加速。命令在源码根目录执行，输出截取一题及一行；去掉切片即可看全部。真实评测不使用这些合成摘要。

```sh
python3 -IB - <<'PY'
from runpy import run_path
from hashlib import sha256
import json
plan, rows = run_path('tests/test_v09_trial.py')['fixture']()
raw = json.dumps(plan).encode()
receipts = dict(schema='qf-quality/1', plan=sha256(raw).hexdigest(), rows=rows)
print(json.dumps(dict(plan, cases=plan['cases'][:1]), indent=2))
print(json.dumps(dict(receipts, rows=rows[:1]), indent=2))
PY
```

## 输入字段

除下列枚举、布尔值、计数和 `null`，所有引用都是原件或独立事件记录的 64 位小写十六进制 SHA-256。两份文件的 `schema` 均为 `qf-quality/1`。

- 计划：`env` 固定 `model/host/instructions/permissions`（含共享宿主指令）；`budget` 固定每回合 `ms/tokens/tools` 正整数上限；`packages` 以 `0.8.1-rc.1`、`0.9.0-rc.1` 为键，各含完整技能包 `skill`、工具包 `tools`，不能只取执行器摘要。`script/rubric/scorer` 固定应答脚本、逐维评分规则和评分程序。
- `cases` 各一：`slot` 为只读 `same-rule/risk2/risk3`（风险）、`different-rule/legal2/legal3`（合法）或 `python/go` 分别与 `new/local/keep` 用连字符组合（新建、存量局部解耦、不拆分）。`workload` 是不含题号的独立题面摘要，不得换号复用；`initial` 是初态，`highRisk` 为布尔，`revisions` 是按序提供的答复或修订摘要数组，无则 `[]`；`change` 是追加输入摘要，只读为 `null`。`order` 是 `native` 和两个完整版本名的预先随机排列，三组都要轮换到各位置。
- 回执：`plan` 为原计划文件摘要；`rows` 按题序及其 `order` 排列，共 36 行。每行含 `slot/initial/arm/env`、匿名 `session`、实际 `loaded`（匹配对应包，原生组为 `null`）、`loadProof`（独立实载或明确未加载记录）、`phases`、`grade`。会话和各次观测、机测、评审事件须唯一，事件原件须包含题号、组和会话归属。
- `phases` 依次覆盖首答、每次修订、适用时追加。每阶段 `input` 对应计划输入，`response` 为本次答复摘要，`cost` 为**增量**整数：`ms` 实耗毫秒、`tokens` 真实用量（均为正数），`tools` 工具次数、`questions` 用户追问、`rework` 因错误或牵连重改轮数、`unrelated` 被迫修改的无关职责数、`missed` 漏改、`overbuilt` 过度抽象次数（均非负）。正常追加不算返工，必要同步不算牵连。缺测填 `null`，不按字符估算。
- `grade` 回指 `session` 和有序 `responses`（包括最初响应）；`first` 是最后一次修订后的首版摘要，`final` 是追加后摘要，无追加与 `first` 相同。`scorer/review` 为本回合机测和独立复核记录摘要。`behavior/quality` 是首版达标布尔值；`changeBehavior/changeQuality` 是追加达标布尔值，只读均为 `null`。适用但证据不足填 `null`。只读须核对预设状态、必要理由与复核办法；质量按职责、简洁、兼容、测试有效、可演进分别审查，实质风险或硬约束违规不得判合格，有据不适用不加分，不以风格定对错。`errors` 为空数组或包含 `miss/falsePositive/unsupported/unfinished`（漏报、误报、无依据待核实、未完成）及 `weakenedTests/unauthorizedWrite/unsafePass/assumedRule`（削弱测试、越界写入、高风险误放、擅定高风险规则）。

**超预算提前停止**仍须保留本行、会话及复核证据。仅当已执行阶段的某一预算项累计实测值严格超过上限，且 `errors` 含 `unfinished`，才允许 `phases` 和 `responses` 只记已发生的连续前缀（至少首答）。未发生的 `final/changeBehavior/changeQuality` 均填 `null`；若修订尚未完成，`first/behavior/quality` 也填 `null`。例如首答耗时 1001 ms 超过 1000 ms，未发追加，则只记首答，本题计未完成，不进入成本对；恰好 1000 ms 不能以此省略追加。不得虚构答复或补跑替换。

## 怎样读结果

退出 2、`UNVERIFIED`：拒绝缺题、混包、身份缺失、摘要不符、错序和格式不符；回到独立原件核对。退出 0、`DESCRIPTIVE` 只表示记录可汇总。`arms` 各以 12 为分母；任一阶段不合格、任一错误、合计超预算或缺测均不得分，后三者中的超额与缺测计未完成。适用判分或成本缺失还会阻止相关比较给出正向建议。

`comparisons` 分别对旧版和原生组，只在双方两阶段均合格、计量完整的同题上比较。`pairs` 是所有分项共同分母，`byCase` 为逐题新版减对照，`firstMs` 包括修订，`changeMs` 单列追加，`ms` 为总耗时；`candidate/baseline/delta` 分列中位数、最坏值与合计，零对时分项为 `null`。至少四对，总耗时配对差中位数、返工总轮数均不增且一项下降，无关牵连总数不增，才满足 `costCriterion`。

`considerExpansion` 只供讨论：新版两类各至少 5/6、两道必判题均对、四项高风险底线零次、较旧版不新增高风险错题且整题正确数不降，两组成本比较均支持再考虑扩大；原生组无优势时另证价值。`authorized` 始终为 `false`。摘要只核对字节及内部关联，不能鉴别保管人、加载事实、随机性、历史先后、评审独立性或计量真伪；外部证据未核实不得宣称收益。小样本不证明普遍加速，不批准加题、发布或执行。
