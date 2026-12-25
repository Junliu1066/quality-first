---
title: 两个可以被推翻的本地迁移实验
category: testing
tags: [experiment, transfer]
---
# 不复制实现，只迁移要验证的行为

以下是独立编写的标准库实验，不是运行上游、验证当前业务或授权采用。技能包提供思路和出处；完整源码包根目录可执行 `python3 -IB -m unittest discover -s tests -p test_v1_transfer.py -v`。本包不附任何上游代码。用外部校验清单核对包与源文件，实验版本由 `practices/evidence.json` 中的 `experiment` 绑定。

## Buffered output

从 `golang/go:export` 的 `encoding/csv.Writer.Flush`、`Error` 和 `TestError` 借鉴一个区分：写入缓冲成功不代表尾部到达接收端。在 Python `BufferedWriter` 下，表头先写入接收端，短行 `b,0` 留在缓冲区。让接收端拒绝第二次写，**在释放测试资源前**读取实际字节和用户看到的成功标志。

|条件|先报成功|刷新后再报告|
|---|---|---|
|尾部拒写|报成功，只有表头|不报成功，只有表头|
|正常写|报成功，表头和末行齐全|报成功，表头和末行齐全|

它只解决假成功，不能保证原文件不变。需要原子替换、断电耐久性或共享盘可见性时，分别在目标介质上验证关闭错误、中断后的旧文件、远端独立读回和替换语义，不能用内存实验代替。

## Inner rollback

从 `django/django:transaction` 的嵌套原子段与 `test_nested_commit_rollback` 提炼：内层失败被外层接受时，谁负责撤销已经执行的那次写？在临时 SQLite 文件先提交 `prior`，随后写入 `outer`、`inner`。在另一个连接下按插入顺序读取整个表：

- 缺陷对照：忽略内层失败后外层提交，错误地保留了三行。
- 使用保存点：内层失败仅留下 `prior, outer`；正常成功留下三行；外层拒绝只剩 `prior`。

这不是所有事务都应部分提交的建议。若业务要求全有或全无，内层失败应使整笔失败。外发通知不能靠数据库回滚撤回；还要独立核对接收端的次数和时序。实验不涉及真实用户、支付、网络或多连接竞争。
