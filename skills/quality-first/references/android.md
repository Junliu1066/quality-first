# Android 原生：切页、重开与数据库核验

先核实应用模块、AndroidManifest、构建变体和实际启动入口。`.kt`、`.java` 只提示语言，不证明是 Android 应用。沿用户操作追到状态持有者、Repository 和数据库，再从独立查询核对页面结果。

## 参照 Google Now in Android

以下为 `android/nowinandroid` 同一提交 `2982e63cb691ad49cd009aab43dc206fee6699c2` 的局部参考（Apache-2.0），不是目标应用的运行证据。

- [OfflineFirstTopicsRepository](https://github.com/android/nowinandroid/blob/2982e63cb691ad49cd009aab43dc206fee6699c2/core/data/src/main/kotlin/com/google/samples/apps/nowinandroid/core/data/repository/OfflineFirstTopicsRepository.kt#L33-L65)：列表和详情都观察本地 DAO，网络增量同步通过 DAO 更新或删除。适用于离线优先读取；不能据此假定远端已经确认写入，也不要求纯本地应用引入同步层。
- [Room TopicDao](https://github.com/android/nowinandroid/blob/2982e63cb691ad49cd009aab43dc206fee6699c2/core/database/src/main/kotlin/com/google/samples/apps/nowinandroid/core/database/dao/TopicDao.kt#L30-L75) 与 [TopicDaoTest](https://github.com/android/nowinandroid/blob/2982e63cb691ad49cd009aab43dc206fee6699c2/core/database/src/androidTest/kotlin/com/google/samples/apps/nowinandroid/core/database/dao/TopicDaoTest.kt#L70-L104)：重复插入忽略、按主键更新、按 ID 删除分别回读行数和字段。单表测试不能证明多表原子性；使用 SQLiteOpenHelper 时保留同样的结果断言，不必换库。
- [Compose NavigationTest](https://github.com/android/nowinandroid/blob/2982e63cb691ad49cd009aab43dc206fee6699c2/app/src/androidTest/kotlin/com/google/samples/apps/nowinandroid/ui/NavigationTest.kt#L110-L129)：关注主题，切到 Interests，再回 For You 断言选中。源码提醒默认页即使关闭恢复也可能通过；增加非默认页的独有状态作对照。切页不等于进程重启。

## 在目标应用上取证

1. **页面切换**：在 Android 模拟器或真机安装本次构建，用隔离数据从实际入口操作。提交一次，切到关联页再返回，检查详情、列表与汇总；重复切换不应再次写入。保留操作前后截图或 UI 树及控件断言。依赖硬件或厂商系统时补目标真机。
2. **重开与跨日**：保留应用数据，结束目标进程后冷启动，核对先前的记录与数量。涉及日期时记录业务时区，用可控时钟分别覆盖日界前后、停留前台和次日重开；检查旧记录仍归原日、新日不重计。区分模拟时钟与真实跨日观察，不修改个人设备时间。
3. **数据库**：对同一隔离文件库在写前、写后、重开后独立按业务键查询，保留脱敏的主键、日期、行数与关键字段。涉及多表原子写时注入中途失败，核对各表均未部分提交，重试只成功一次。内存库不能证明持久化。
4. **JUnit 与设备记录**：分列 JVM 单测和设备仪器测试，附提交、变体、设备类型及 API 级别、实际任务、退出码、JUnit XML 路径、用例名和通过/失败/跳过数。核对必测用例确实执行。无设备、空套件或缺少必测证据时标为待验证；构建成功、JVM 测试或数据库结果都不能替代移动 UI 实测。

## 在已准备的隔离设备上直接采集

从本技能目录运行 `python3 -IB scripts/android_run.py`。默认仅检查本机 SDK 的 `platform-tools/adb`（macOS `~/Library/Android/sdk`、Linux `~/Android/Sdk`）并尝试列出设备；不会自动选机，退出 2。另设 `--adb` 必须给绝对路径并同时提供受信计划。不要从候选仓库加载工具或计划。

由审查方在候选目录外固定计划，摘要分别取自独立核准的 adb、应用 APK 和测试 APK，不能用当前设备的回读值当期望。以下占位文字须替换为 64 位小写十六进制 SHA-256：

```json
{
  "adb": "工具摘要",
  "package": "org.demo",
  "testPackage": "org.demo.test",
  "apk": "应用摘要",
  "testApk": "测试摘要",
  "cases": ["org.demo.Flow#save"],
  "controls": {"count": "7"}
}
```

```sh
python3 -IB scripts/android_run.py --plan /trusted/android.json --serial emulator-5554
```

仅用于已授权、独占、使用合成数据的设备和可信本机 adb 服务。优先 Android 模拟器；物理设备还需单独授权并显式加 `--allow-physical`。不安装、不启动模拟器、不接受协议；运行仪器测试本身会影响应用状态。仅支持标准单 APK、AndroidJUnitRunner 和普通具名方法；分包、未知协议或无法读摘要时不认定匹配。

1. 按序列唯一匹配在线 transport，核对模拟器属性、API、启动标识、测试组件和目标包。用 `pm path` 定位两份实装 APK 并逐一计算 SHA-256。匹配结论前复查会话、工具、计划和实装版本。
2. [Android 命令行测试](https://developer.android.com/studio/test/command-line)的 `am instrument -w -r -e class` 只选择清单内方法。按 [AndroidX InstrumentationResultPrinter](https://github.com/android/android-test/blob/main/runner/android_junit_runner/java/androidx/test/internal/runner/listener/InstrumentationResultPrinter.java) 的状态字段配对开始和结束，逐例核对序号、总数和身份；全部成功还须 JUnit 汇总一致及最终 `INSTRUMENTATION_CODE: -1`。退出码为零本身不够。
3. 仅在仪器测试全通过后，通过 [UI Automator dump](https://android.googlesource.com/platform/frameworks/uiautomator/+/master/cmds/uiautomator/src/com/android/commands/uiautomator/DumpCommand.java) 读取当前活动窗口，要求根节点属于目标包，且每个预期控件在该包内按完整资源 ID 唯一命中并精确匹配文本（示例 `org.demo:id/count`）。测试结束已退回桌面、设备不支持终端输出或缺树时不能证明 UI；这张终态快照不证明逐步操作、重启持久性或数据库一致性。

**可见性只查反证。** 预期控件自身或任一祖先出现 `visible-to-user`、`visibleToUser`、`visible`、`displayed` 为 `false`，`hidden` 为 `true`，`visibility` 为 `invisible`、`gone`、`4`、`8`，或 `bounds` 宽高任一为零，均判控件不符。子节点声明可见不能抵消祖先隐藏；隐藏的同 ID 节点仍参与唯一性检查。布尔值只接受 `true`、`false`，`visibility` 的可见值为 `visible` 或 `0`。边界格式为 `[左,上][右,下]`，坐标须为有符号 32 位十进制整数。边界倒置、格式异常、上述标志值未知或 ID 重复时判证据不足。兼容省略这些属性的 UI 树；文本匹配不代表屏幕上实际可见，遮挡、透明度和屏幕外位置仍需另验。

标准输出 JSON 含随机轮次、检查结果及 `raw` 中的命令参数、退出码、原始文本和 stdout 摘要。设备列表、界面文字和失败栈可能含敏感信息，仅在受控目录单独保留原件，分享前脱敏；本地报告不防事后篡改。退出 0 仅表示本轮观测匹配；1 测试失败或控件不符；2 环境或证据不足（含空套件、跳过、错包）；3 指纹或会话漂移。始终 `authorized=false`，不作为发布许可。
