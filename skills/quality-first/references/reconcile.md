# 复核预期、观测与解释

只在有两份独立、受保护的输入时运行。审查者固定契约，独立观察器记录相同制品、用例和操作序列；各自从可信渠道取得原件 SHA-256。两份摘要、来源身份和本次 subject 必须由外部核实，不能让候选或模型自选。程序核对字节和关联，不证明来源独立、观测真实或覆盖充分。

```sh
python3 -IB scripts/reconcile.py plan.json "$PLAN_SHA" trace.json "$TRACE_SHA" --check-claims < claims.json
```

按以下顺序分别保存为三个文件（示意 subject 请替换为受测指纹）。

```json
{"subject":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","source":"contract","mode":"each","expected":{"A":[8,8],"B":[0]}}
```
```json
{"subject":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","source":"readback","observed":{"A":[8,0],"B":[0]}}
```
```json
{"A":["ok",8,"equal"],"B":["ok",0,"equal"]}
```

每个键对应独立输入，数组按受保护计划的步骤顺序排列，值为整数、布尔或字符串，缺失不得填零。`each` 定位首个不符步骤，全符则取最后一步；`final` 只判末态但仍须交齐各步。结论按键填 `[ok或bug,该步实际值,equal或different]`；原因码表示两值是否严格同型同值。解释只翻译该行，不另写相反判断。自由文本不能自动验真。省略 `--check-claims` 只比较双份证据，不检查模型答卷。

示例应阻断：第 1 项第 2 步不符，答卷第 1 项冲突。序号按契约顺序从 1 开始。`rows` 只列可判定项；观测缺项、缺步、空数组或多步的项列入 `incomplete`，不猜测步骤对齐。指纹不同、来源相同、重复键或摘要不符时，整对证据不可用。

整项缺失另列 `missingObservations`；计划外用例仅计数 `extraObservations`。离线命令为兼容旧协议，键集合不同仍返回 2，但保留共有项差异和未决序号。正式复核时，若只是少了整项且其他项已有可信违反，仍返回 `BLOCK`；混入计划外身份时为 `UNVERIFIED`。

答卷漏答和不符分别列为 `missingClaims`、`mismatchedClaims`，`conflicts` 汇总冲突序号；`extraClaims` 只计多答数量。整份答卷不可读、重复键或格式无效时标 `invalidClaims`，不能据此认定每项都答错。不输出用例键、来源名、路径、原值或自由文本。

- `MATCH` / 0 仅指所比内容匹配。省略答卷时 `claimsChecked=false`，不代表答卷已核实。
- `BLOCK` / 1 表示有确定违反，优先于缺步、缺答或答卷冲突。
- `UNVERIFIED` / 2 表示证据不足或只有答卷问题。每份输入最多 1 MiB、4096 项，须使用独立普通文件。任何结果都不授权合并。

## 正式复核与离线比对

上述命令始终是离线比对，`confirmed=false`。两份文件自报同一个 `subject`、不同的 `source` 或自行计算两个摘要，都不证明对象是当前候选或来源确实独立。

正式复核由受保护的审查程序先计算当前 `subject`，与答卷、比对结果和清单无关。独立审查者核对契约与观察器的来源身份、版本和实际运行证据，再把计划、观测、答卷与下列清单放在所有受审目录之外的同一受控目录。`path` 只准写同目录文件名，不准使用链接；摘要均为原文件字节的 SHA-256 小写十六进制。示意占位符必须替换。

```json
{"subject":"<当前审查指纹>","plan":{"path":"plan.json","sha256":"<计划摘要>"},"trace":{"path":"trace.json","sha256":"<观测摘要>"},"claims":{"path":"claims.json","sha256":"<答卷摘要>"}}
```

受控环境独立提供清单原件的 `QF_TRUSTED_RECONCILE_SHA256`，不得从候选、答卷或提交者提供的命令临时取值。调用 `reconcile.review(path, subject, roots=roots)`，传入所有受审根目录。缺锚、清单变动或与当前对象不符时不采信，仍可另跑离线命令。已固定的两份原件证明违反时，即使答卷损坏也保留阻断。

`receipt` 记录 `subject`、`mode`、`planSha256`、`traceSha256`、`toolSha256`、`claimsSha256` 和 `manifestSha256`；未核到的答卷摘要及离线清单摘要为空。`confirmed=true` 表示本次受信复核的证据完整且答卷与事实一致，答卷如实指出错误时仍是 `BLOCK`。只有同时为 `MATCH` 才是限定范围的正式相符；`authorized` 始终为假。回执不是签名，复验须重读受保护的原件。
