---
title: 工程经验目录与代码范例
category: architecture
tags: [experience, source, review]
---
# 从用户遇到的问题找参照

由宿主 AI 用自己的文件搜索和阅读能力查阅。先看项目已确认的规范、实现和回归测试，证据足够就停。缺口明确时再打开下表中的相关文件，不必加载整库、运行查询命令或安装依赖。

|要判断的事情|上游材料|用于构造反例的本地推演|
|---|---|---|
|值、类型和资源归谁，失败能否被调用者察觉|[基础库](practices/foundations.json)|[语言与测试](practices/languages.json)|
|表单重排后错误指向哪行，键盘能否离开弹窗|[Web 与测试](practices/web.json)|[客户端](practices/clients.json)|
|请求已提交但没回包，重试会不会重复写|[服务与基础设施](practices/services.json)|[存储与并发](practices/storage.json)|
|跨端恢复、工具调用、模型中断和结果归属|[平台与 AI](practices/platform.json)|[业务与 AI 工作流](practices/workflows.json)|
|优惠、库存、退款、权限的规则由谁决定|[业务系统](practices/business.json)|[架构与职责](practices/design.json)|

**怎么看一张卡：** 先读 `ask` 看对象、动作方向和时点，再看 `avoid` 排除不适用条件，最后从 `probe` 提炼本项目的反例。上游资料按 `repo` 和 `ref` 定位版本，`points[].path` 指向实现，`test` 为空即缺配对测试；分支名不是固定提交。本地推演的 `ref` 只标灵感来源，不是上游行为或实测。用[固定专题与原始链接](catalog.md)、[原始卡](benchmarks.json)、[专题补充](practices/originals.json)和[核读记录](practices/evidence.json)查证。无法核实版本、许可或结果时，仅作线索。

## 两个可直接阅读的代码范例

以下是按行为独立编写的示意，变量由调用方提供。跨语言借鉴的是验证方法，项目标准和业务决定仍以本项目为准。

### 导出：什么时候可以提示成功？

适用：写入有缓冲，末尾可能延迟失败。错误做法是最后一次 `Write` 成功便通知用户。Go 示例中，`w` 为 `*csv.Writer`：

```go
if err := w.Write(record); err != nil {
    return err
}
w.Flush()
return w.Error()
```

让接收端接受表头、拒绝末行刷新，确认没有显示成功；正常组重新打开并核对整份数据。此处没有证明文件关闭、原子替换或远端持久化。出处：[Go 实现](https://github.com/golang/go/blob/197c608183d28429934f096f378eb53239472ce7/src/encoding/csv/writer.go#L125) · [对应测试](https://github.com/golang/go/blob/197c608183d28429934f096f378eb53239472ce7/src/encoding/csv/writer_test.go#L77)。

### 局部失败：是否允许外层继续？

适用：业务明确允许可选写入失败，核心记录仍须提交。若两项必须共同成功，不要捕获内层异常。Django 示例中在内层事务**外面**捕获预期错误：

```python
from django.db import IntegrityError, transaction

with transaction.atomic():
    save_required()
    try:
        with transaction.atomic():
            save_optional()
    except IntegrityError as exc:
        if not is_expected_conflict(exc):
            raise
        record_skipped_conflict()
```

反例：在同一事务里吞掉错误，或外层回滚后仍发送通知。让可选步骤写入后失败，外层结束再用独立连接核对核心记录存在、可选记录不存在；另验两项正常和外层失败。跨服务通知不受数据库回滚保护。出处：[Django 实现](https://github.com/django/django/blob/7045038d1c888baf7efa694770e04b04fbfbce6b/django/db/transaction.py#L230) · [测试](https://github.com/django/django/blob/7045038d1c888baf7efa694770e04b04fbfbce6b/tests/transactions/tests.py#L98) · [两项本地迁移实验](transfer.md)。

## 资料维护者使用

审计范围是结构化卡片与登记的关联材料，不检查本页 Markdown 代码示例的语义。样例适用性须对照原实现、测试和项目条件另验。

仅在维护资料时，从可信技能目录运行 `python3 -IB scripts/experience.py --audit`。核对本地卡、引用、配套测试与指纹，报告移动版本、过期和冲突线索。`AUDITED` 表示完成清点，仍须看缺口；`UNVERIFIED` 表示材料无法核实。该检查不访问目标项目、不联网、不执行上游测试。资料变化须独立复核，不能用新摘要给新内容自证。
