---
title: 标杆项目与反例索引
category: architecture
tags: [reference, benchmark, testing]
---
# 15 个开源模块：学什么、怎么验、何时不能用

按具体场景检索，不给整个仓库背书。固定版本源码、测试与相关历史提交已静态对读，未运行上游项目。验证建议是面向本项目的独立设计，不意味着上游测试已覆盖它。许可取自仓库元数据，不授权复制。

## google/guava · java / rate · guava

- 借鉴：限流器把是否能等到许可和实际等待分开。
- 在本项目验证：第二次立即请求不能又获许可；超时后不消耗下一次机会。
- 不照搬：限速不是并发上限，也不保证跨节点公平。
- [源码](https://github.com/google/guava/blob/e8851ca8d861a324a12fe61207e171a0121e86fd/guava/src/com/google/common/util/concurrent/RateLimiter.java#L417) · [测试](https://github.com/google/guava/blob/e8851ca8d861a324a12fe61207e171a0121e86fd/guava-tests/test/com/google/common/util/concurrent/RateLimiterTest.java#L68) · [历史变更](https://github.com/google/guava/commit/b0ab782522cbc48dbd73d1fe6d8bf0aa9c1fe52f)：调整条件分支和等待计算（未同改所列测试文件）。许可：Apache-2.0。

## facebook/react · javascript / identity · react

- 借鉴：集中生成子元素键，并转义外部键。
- 在本项目验证：重排带键列表时状态应跟随原对象，邻项不串位。
- 不照搬：索引回退不能充当稳定业务主键。
- [源码](https://github.com/facebook/react/blob/e1dc39a000fdca480a56ed38ea9fbb25c1729037/packages/react/src/ReactChildren.js#L74) · [测试](https://github.com/facebook/react/blob/e1dc39a000fdca480a56ed38ea9fbb25c1729037/packages/react/src/__tests__/ReactChildren-test.js#L277) · [历史变更](https://github.com/facebook/react/commit/eb89912ee5ace8bf8e616cca5a6aeebcd274b521)：实验性键使用功能开关（未同改所列测试文件）。许可：MIT。

## microsoft/vscode · typescript / cancel · vscode

- 借鉴：取消信号由来源持有，监听者不负责取消其他任务。
- 在本项目验证：重复取消只触发一次，释放监听不应误取消无关任务。
- 不照搬：请求取消不是事务回滚。
- [源码](https://github.com/microsoft/vscode/blob/964c2976be26b072082904cd94e867e160c86b85/src/vs/base/common/cancellation.ts#L160) · [测试](https://github.com/microsoft/vscode/blob/964c2976be26b072082904cd94e867e160c86b85/src/vs/base/test/common/cancellation.test.ts#L33) · [历史变更](https://github.com/microsoft/vscode/commit/628d3553596e5a534238c07c6e51e2545107791b)：共享服务迁移到取消令牌（同次更新所列测试文件）。许可：MIT。

## vuejs/core · vue / derived · core

- 借鉴：读取时刷新计算结果，区分派生值和可写源。
- 在本项目验证：未读取不触发昂贵计算；依赖变化后读取新值。
- 不照搬：不在推导函数中做持久化。
- [源码](https://github.com/vuejs/core/blob/ede97e29f65bf635c08136a35b2b36d0eb6eb23e/packages/reactivity/src/computed.ts#L131) · [测试](https://github.com/vuejs/core/blob/ede97e29f65bf635c08136a35b2b36d0eb6eb23e/packages/reactivity/__tests__/computed.spec.ts#L54) · [历史变更](https://github.com/vuejs/core/commit/aa9ef2386a0cd39a174e5a887ec2b1a3525034fc)：修正批处理中通知标志清理（未同改所列测试文件）。许可：MIT。

## vuejs/pinia · vue / state · pinia

- 借鉴：集中应用局部补丁并保留其他字段。
- 在本项目验证：修改一个嵌套值后，检查兄弟节点与数组替换语义。
- 不照搬：并非所有对象都适用递归合并。
- [源码](https://github.com/vuejs/pinia/blob/fd007fb559466f4b699ea3794b1f945369c0d8c9/packages/pinia/src/store.ts#L289) · [测试](https://github.com/vuejs/pinia/blob/fd007fb559466f4b699ea3794b1f945369c0d8c9/packages/pinia/__tests__/store.patch.spec.ts#L103) · [历史变更](https://github.com/vuejs/pinia/commit/a4eb2c581aab47916fa9531aee38a0e01af61617)：修复对象补丁对浅引用的触发（同次更新所列测试文件）。许可：MIT。

## nodejs/node · javascript / cancel · node

- 借鉴：流水线统一处理失败、取消与收尾。
- 在本项目验证：先失败再取消要保留原始错误；正常流仍结束一次。
- 不照搬：销毁流不代表远端未提交。
- [源码](https://github.com/nodejs/node/blob/fcd9b9261b1d92b7c78ee4815388cafb8b523424/lib/internal/streams/pipeline.js#L232) · [测试](https://github.com/nodejs/node/blob/fcd9b9261b1d92b7c78ee4815388cafb8b523424/test/parallel/test-stream-pipeline.js#L492) · [历史变更](https://github.com/nodejs/node/commit/4d2d6de1b6b9a50c19bee51715e4ee242d80ffd7)：修复取消错误掩盖实际失败（同次更新所列测试文件）。许可：待核实，仅供调查。

## eslint/eslint · javascript / lint · eslint

- 借鉴：依赖控制流判断可达性，区分声明和可执行语句。
- 在本项目验证：抛错后的调用应报告，静态导入不误报。
- 不照搬：不能靠逐行正则推断控制流。
- [源码](https://github.com/eslint/eslint/blob/9eb40102eb8a7facf35e79e03ae9cf61c1de2396/lib/rules/no-unreachable.js#L148) · [测试](https://github.com/eslint/eslint/blob/9eb40102eb8a7facf35e79e03ae9cf61c1de2396/tests/lib/rules/no-unreachable.js#L116) · [历史变更](https://github.com/eslint/eslint/commit/9f4a364ab0ade048dfce1f37792b1d461d866e55)：排除静态导入误报（同次更新所列测试文件）。许可：MIT。

## python/cpython · python / queue · cpython

- 借鉴：区分停止接单与已排队任务的处理。
- 在本项目验证：非立即关闭时旧任务能取完，空队列等待者能退出。
- 不照搬：强制退出不代表全部工作成功。
- [源码](https://github.com/python/cpython/blob/fd72cec12d542c382e8b22005a8e923feb60d23a/Lib/queue.py#L177) · [测试](https://github.com/python/cpython/blob/fd72cec12d542c382e8b22005a8e923feb60d23a/Lib/test/test_queue.py#L254) · [历史变更](https://github.com/python/cpython/commit/6bc0b33a91713ee62fd1860d28b19cb620c45971)：修复非立即关闭时读取者未唤醒（同次更新所列测试文件）。许可：待核实，仅供调查。

## django/django · python / transaction · django

- 借鉴：事务作用域管理保存点和失败传播。
- 在本项目验证：内部失败只回滚对应保存点；外层失败不能留下内部写入。
- 不照搬：数据库事务不能撤回已发出的外部消息。
- [源码](https://github.com/django/django/blob/7045038d1c888baf7efa694770e04b04fbfbce6b/django/db/transaction.py#L230) · [测试](https://github.com/django/django/blob/7045038d1c888baf7efa694770e04b04fbfbce6b/tests/transactions/tests.py#L98) · [历史变更](https://github.com/django/django/commit/bdbda29c3e126754c3ae04ceb5c5d35d49aae01c)：避免非事务装饰器修改原视图（未同改所列测试文件）。许可：BSD-3-Clause。

## fastapi/fastapi · python / cache · fastapi

- 借鉴：按依赖键复用结果，明确绕过缓存的入口。
- 在本项目验证：同请求重复读取与禁用缓存对照，下一请求不能复用上次结果。
- 不照搬：不能把请求缓存扩成跨身份全局缓存。
- [源码](https://github.com/fastapi/fastapi/blob/fa942656050bc6f5db4b0191f8edb54cabc8a7af/fastapi/dependencies/utils.py#L783) · [测试](https://github.com/fastapi/fastapi/blob/fa942656050bc6f5db4b0191f8edb54cabc8a7af/tests/test_dependency_cache.py#L74) · [历史变更](https://github.com/fastapi/fastapi/commit/deddb98ff24b5123941711ccd0612137c3638d5a)：扩展上下文管理器依赖支持（未同改所列测试文件）。许可：MIT。

## psf/requests · python / redirect · requests

- 借鉴：重定向时单独判断能否保留认证信息。
- 在本项目验证：跨主机跳转移除认证，对照同源与协议降级。
- 不照搬：不可把第三方库的特殊例外直接当本项目授权。
- [源码](https://github.com/psf/requests/blob/76dfda3dbbe33933fa68700320ad889a3b97aa6a/src/requests/sessions.py#L154) · [测试](https://github.com/psf/requests/blob/76dfda3dbbe33933fa68700320ad889a3b97aa6a/tests/test_requests.py#L1940) · [历史变更](https://github.com/psf/requests/commit/e511bc72777a94c45d004e010c597925092e1efe)：修正请求头输入可变性相关类型（未同改所列测试文件）。许可：Apache-2.0。

## golang/go · go / export · go

- 借鉴：编码和目标写入解耦，刷新后显式查错。
- 在本项目验证：短记录缓冲后目标拒写不能返回成功；其他导出正常。
- 不照搬：写入失败不能推定目标未收到部分内容。
- [源码](https://github.com/golang/go/blob/197c608183d28429934f096f378eb53239472ce7/src/encoding/csv/writer.go#L125) · [测试](https://github.com/golang/go/blob/197c608183d28429934f096f378eb53239472ce7/src/encoding/csv/writer_test.go#L77) · [历史变更](https://github.com/golang/go/commit/d75ee813b50e1ff2fec72d501b7b77bc868a3228)：优化特殊字段引号判定（同次更新所列测试文件）。许可：BSD-3-Clause。

## kubernetes/kubernetes · go / queue · kubernetes

- 借鉴：分开记录正在处理的键和需要再次处理的键。
- 在本项目验证：同一键执行中重复加入，完成后仅补一次；不同键独立。
- 不照搬：仅适合按键合并的任务，不能吞掉逐笔交易。
- [源码](https://github.com/kubernetes/kubernetes/blob/0e29604183f53c11154cbe6d48b7a4ab79f06fd4/staging/src/k8s.io/client-go/util/workqueue/queue.go#L252) · [测试](https://github.com/kubernetes/kubernetes/blob/0e29604183f53c11154cbe6d48b7a4ab79f06fd4/staging/src/k8s.io/client-go/util/workqueue/queue_test.go#L249) · [历史变更](https://github.com/kubernetes/kubernetes/commit/bdb2e37781aec3bfec477a7beddd9fa5ac4eab1b)：修复队列优雅关闭（未同改所列测试文件）。许可：Apache-2.0。

## uber-go/zap · go / logging · zap

- 借鉴：扇出写入收集各目标的错误并分别刷新。
- 在本项目验证：一个目标失败仍检查另一目标；同步错误要可见。
- 不照搬：不能把部分成功当成全失败后盲目重放。
- [源码](https://github.com/uber-go/zap/blob/4892335e05f14bce8a98a69a577fcf3844a42623/zapcore/tee.go#L82) · [测试](https://github.com/uber-go/zap/blob/4892335e05f14bce8a98a69a577fcf3844a42623/zapcore/tee_test.go#L175) · [历史变更](https://github.com/uber-go/zap/commit/e15639dab1b6ca5a651fe7ebfd8d682683b7d6a8)：改用多错误聚合（未同改所列测试文件）。许可：MIT。

## TNG/ArchUnit · java / architecture · archunit

- 借鉴：对比既有与新增违规，已消除的违规重新出现仍报告。
- 在本项目验证：存储不可更新时仍能看到新增违规，不能用总数相抵。
- 不照搬：不可让候选分支自行重置违规基线。
- [源码](https://github.com/TNG/ArchUnit/blob/1a5365927197c44ff5d144cbcb94a4f4f0554d57/archunit/src/main/java/com/tngtech/archunit/library/freeze/FreezingArchRule.java#L144) · [测试](https://github.com/TNG/ArchUnit/blob/1a5365927197c44ff5d144cbcb94a4f4f0554d57/archunit/src/test/java/com/tngtech/archunit/library/freeze/FreezingArchRuleTest.java#L484) · [历史变更](https://github.com/TNG/ArchUnit/commit/03c32e7f6cc26270998e0f1ca2018c41ec6c8a29)：修复清理存储失败时丢失新违规（同次更新所列测试文件）。许可：Apache-2.0。
