---
title: 主机原生测试原件
category: runbook
tags: [python, go, node, regression]
---
# 核对主机原生测试

只能在**已经隔离、获准执行、无凭据、禁网、限资源**的受管环境，针对已审过的合成项目运行。`--managed` 是操作者的明确确认，不创建沙箱，也不证明授权。测试、依赖、工具链、PATH 和缓存都必须受信；不得在本机直接运行未审项目。必测清单和预期版本由候选外的复核者提供，不要从本次结果反填。项目目录用独立干净副本，报告保存到项目之外。

```sh
N=skills/quality-first/scripts/native_run.py
python3 -IB "$N" python /fixtures/python --managed --require test_demo.Case.test_ok
python3 -IB "$N" go /fixtures/go --managed --require example.org/demo.TestOK
python3 -IB "$N" node /fixtures/node --managed --require 'demo.test.js::保存'
```

每个 ID 重复一次 `--require ID`，核对完整集合，不是筛选器。不给自定义命令、脚本参数或安装步骤。

- Python 3.11+：`-ISB` 子进程，项目根 `unittest.discover('.')`，按 `test.id()` 检查开始和完成。使用标准库，测试目录遵循 unittest 可发现包规则。预期失败也不算成功。
- Go：模块根须有 `go.mod`；`go test -json -count=1 -mod=readonly ./...`，关闭代理、工作区和工具链下载。按 `包导入路径.测试名` 识别，子测和父测分别列出；不接受整包 skip。仅支持本地已有依赖。
- Node：在 Node 24 实测 `node --test`，固定报告器读取具名事件、逐文件和全局汇总。只支持唯一顶层 `test`，ID 为 `项目相对文件名::测试名`。无测试时的文件占位成功、套件、嵌套、缺逐文件汇总均不能通过。

Python 的 `subTest` 只列父用例 ID；任一子测失败或报错记父用例失败，优先于跳过。只有跳过和成功时，只要存在跳过就不能通过。运行期间若捕获到协程对象对应的未等待 `RuntimeWarning`，即使原生 `cases` 显示通过，工作进程也非零退出，单有此告警时为 `NEEDS_EVIDENCE`。普通打印和同文日志不触发。运行器同时检查误用的测试方法、模块与类夹具、生成器以及结束时仍被引用的未完成协程。已关闭而未运行、主动篡改测试环境或回执之后的动作仍不能保证检出。

`scope=execution_inventory_only`：`MATCH` 只核对执行清单，不证明业务断言有效。仅打印的测试仍可匹配；关键行为另需用已知错误版与正常版做对照。

退出 `0 MATCH` 仅指本次具名结果完整、全部通过、原生进程退出 0、运行前后 SHA-256 一致。`1 BLOCK` 表示检出失败，`2 NEEDS_EVIDENCE` 表示证据不足，包括跳过、空测、缺测、多测、结果异常、版本变化、缺工具或 120 秒超时。始终 `authorized=false`。本地 JSON 的 `before/after` 覆盖整个项目树的相对路径、模式与文件内容；拒绝符号链接、多链接文件、特殊文件和 `.pyc`。核对 `before` 与受保护快照，单次前后一致不能证明版本正确，也不排除中途修改又恢复、外部依赖变化或伪造。

已完成的子进程保留 `exitCode`、`stdout`/`stderr`（原字节 Base64 和 SHA-256）；可解析时另列 `cases`、`missing`、`extra`。原件可能含绝对路径、日志和错误详情，Base64 不是脱敏，只限本地保管；结果不能替代独立验收或发布许可。POSIX 运行器合计限制标准输出与错误流 8 MiB，超时、输出超限或异常时清理同一进程组；观察器每次 15 秒，管道合计 2 MiB、回执 1 MiB。进程主动脱离、磁盘、网络、内存和总时限由外层隔离器约束。无此条件只读调查。
