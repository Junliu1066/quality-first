"""Normalize public keywords without returning text extracted from a private task."""
import re

from practice_catalog import normalize


_IRREGULAR = {'sent': 'send', 'unsent': 'unsend', 'lost': 'lose', 'broke': 'break', 'broken': 'break',
              'wrote': 'write', 'written': 'write', 'readers': 'reader', 'ran': 'run', 'began': 'begin',
              'held': 'hold', 'paid': 'pay', 'stuck': 'stick', 'took': 'take', 'overwrote': 'overwrite',
              'overwritten': 'overwrite', 'dropped': 'drop', 'gone': 'disappear', 'hid': 'hide'}


def _forms(word):
    # Keep identifiers intact. Inflections are only additional search keys.
    if word in _IRREGULAR:
        return [_IRREGULAR[word]]
    if word.endswith(('lling', 'lled')) and word.startswith('cancell'):
        return ['cancel']
    if word.endswith('ies'):
        return [word[:-3] + 'y']
    if word.endswith('ied') and len(word) > 4:
        return [word[:-3] + 'y']
    if word.endswith(('ches', 'shes', 'sses', 'xes', 'zes')):
        return [word[:-2]]
    if word.endswith(('ing', 'ed')):
        stem = word[:-3] if word.endswith('ing') else word[:-2]
        if len(stem) >= 3:
            if stem[-1] == stem[-2] and not stem.endswith(('ll', 'ss', 'zz')):
                return [stem[:-1]]
            return [stem, stem + 'e'] if len(stem) >= 4 else [stem + 'e']
    if word.endswith('s') and not word.endswith(('ss', 'is', 'us', 'js')):
        return [word[:-1]]
    return []


def searchable(task):
    original = normalize(task)
    split = normalize(re.sub(r'(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])', ' ', task))
    forms = {form for w in re.findall(r'\b[a-z]+\b', split) if len(w) >= 5 or w in _IRREGULAR for form in _forms(w)}
    return ' | '.join(dict.fromkeys([original, split, *sorted(forms)]))


# Only expand into existing public terms. Matching the domain and the action
# remains the responsibility of the card; no task-specific topic overrides.
_EQUIVALENTS = (
    (r'不见了|没了|丢了|不见踪影|消失了|漏了|漏掉了|不再出现|找不回', '丢失'),
    (r'同一(?:毫秒|秒|分钟|时刻)|时间戳.{0,4}(?:相同|一样|重复)|(?:相同|一样).{0,4}时间戳', '同一时间'),
    (r'一改.{0,6}也变|改.{0,6}跟着变|只(?:想|需|要)?(?:调整|修改|改|变更)|单独改', '独立调整'),
    (r'碰巧|恰好|刚好|数值相等|值一样|金额相同', '相同数值'),
    (r'掉线|断连|失去连接|连接.{0,3}断了', '断开后'),
    (r'重新连上|再次连上|又连上|恢复连接|恢复联网', '重连'),
    (r'配置.{0,4}监听|监听.{0,4}配置', '配置监听'),
    (r'写到一半|输入到一半|填到一半|打了一半|尚未保存|正在编辑', '未保存内容'),
    (r'抹掉|冲掉|被覆盖|盖掉|被清掉', '被覆盖'),
    (r'没有传|没传|漏传|省略.{0,3}(?:参数|实参)', '省略参数'),
    (r'先后调用|第二次|下一次调用|上次.{0,5}(?:内容|数据|结果)|串单', '上次调用'),
    (r'回包丢了|收不到回执|没收到响应|没拿到回执', '响应丢失'),
    (r'作废|已经关闭', '已关闭'),
    (r'已失效|已过期', '过期'),
    (r'收款成功|扣款成功|到账通知|付款成功', '付款结果'),
    (r'迟来|晚来了|才到达|才收到|这才到|才回来', '晚到'),
    (r'\b(?:earlier|historical|archived|previously|at the time|as of|at signing)\b', 'history'),
    (r'\b(?:altered|changes? (?:as well|too)|also (?:changed|changes)|retroactively|mutates?)\b', 'mutated'),
    (r'\b(?:purge[ds]?|evict(?:s|ed)?|invalidat(?:e[ds]?|ion))\b', 'invalidate'),
    (r'\b(?:repopulat\w*|reinsert\w*|rebuilds? the cache|fills? it again)\b', 'refill'),
    (r'\b(?:removal|tombstone[sd]?|deletion|erased|unpublish\w*|recalled)\b', 'deleted'),
    (r'\b(?:visible again|shows? up again|comes? back|was back|reappeared|resurrect\w*)\b', 'reappear'),
    (r'\b(?:disconnect\w*|connection (?:dropped|closed|broke)|link dropped|cut short)\b', 'interrupted'),
    (r'\b(?:dragged|dragging|drag|moved|swapped)\b.{0,45}\b(?:rows?|items?|lines?|around|positions?)\b', 'reorder'),
    (r'\b(?:rows?|items?)\b.{0,30}\b(?:error|reject\w*|invalid)\b|\b(?:reject\w*|invalid|error)\b.{0,60}\brow\b', 'row validation'),
    (r'\b(?:accepts? twice|charged (?:me )?again|second charge|billed twice)\b', 'duplicate charge'),
    (r'\b(?:older|outdated|obsolete|out of date|prior version)\b', 'stale'),
    (r'\b(?:retried|retrying|redeliver\w*|replayed)\b', 'retry'),
    (r'\b(?:http )?(?:400|401|403|404|408|409|413|422|429|500|502|503|504)\b.{0,48}\b(?:retri\w*|retry\w*|response|status|error)\b', 'http'),
    (r'\b(?:closed?|closes|closing|destroyed)\b', 'closed'),
    (r'\b(?:default|optional)\s+(?:arg|parameter|value)\b|\w+\s*=\s*(?:\[\]|\{\})', 'default argument'),
    (r'\b(?:edit(?:ing|ed)?|typing)\b.{0,30}\b(?:title|field|input|form)\b', 'edited fields'),
    (r'\b(?:text|form|draft)\b.{0,26}\b(?:cleared|wiped|replaced|reset)\b', 'lost changes'),
    (r'\b(?:units?|uom) (?:of measure|conversion|pricing)|\b(?:per unit|unit based)\b', 'uom'),
    (r'\b(?:tiered|bulk|wholesale|minimum quantity|volume) (?:price|pricing|discount|break)\b', 'quantity price rule'),
    (r'\b(?:earlier|previous|older|stale|obsolete|old) (?:generation|consumer|worker|group|owner)\b', 'generation'),
    (r'\b(?:also|both|together|same) (?:level|limit|threshold|spend|minimum|amount)\b', 'threshold'),
    (r'(?:批量|批处理|任务|工作流).{0,28}(?:重试|退避)', '重试任务'),
    (r'付款授权|支付授权|冻结款|冻结资金|资金预扣', '预授权'),
    (r'先发.{0,8}后到|晚了|后到的|才返回|晚回来', '晚返回'),
    (r'搜索.{0,3}(?:词|结果|联想)|输入的关键词|输入了新词', '搜索结果'),
    (r'点了两次|连按|连点|双击|反复点击', '重复点击'),
    (r'同一笔|同一个操作|同一请求|同一张单', '同一操作'),
    (r'撤销了消息|收回消息|撤掉消息|撤回了', '撤回'),
    (r'没拿到锁|锁过期|锁已经过期|租约到期', '租约失效'),
    (r'服务退出|服务关闭|关闭服务|停止接单|优雅关闭|准备下线', '优雅停机'),
    (r'锁住|互相等待|等对方释放', '锁等待'),
    (r'页面关掉|关闭标签页|页面关闭|关掉网页', '关掉页面'),
    (r'拿不到连接|没有空位|用光|占光|全被占', '耗尽'),
    (r'只剩一(?:份|个|张|件|套|席)|最后一(?:个|张|份|席|套)', '余量'),
    (r'第二次.{0,8}还|反复执行|执行两遍|执行了两次|处理两遍', '重复执行'),
    (r'重启后|再次打开|关闭再打开|杀掉重开', '重开'),
    (r'旧的?(?:价格|版本|内容|记录|数据|地址|配置|缓存)|改动前的值|更新前的值|之前的值', '旧值'),
    (r'重新?打开|再打开|再次开启|重建窗口', '重新打开'),
    (r'关(?:闭|掉).{0,8}(?:窗口|页面)|(?:页面|窗口).{0,8}关(?:闭|掉)', '关闭后'),
    (r'单跑|单独执行|单独运行|独立运行|单测正常', '单独跑'),
    (r'互不影响|互不干扰|互相干扰|互相影响|彼此独立', '隔离'),
    (r'先返回|后到先回|先后颠倒|前后颠倒|顺序.{0,4}(?:颠倒|乱了)|先完成的先', '返回顺序'),
    (r'先发.{0,5}晚|后发.{0,5}先|晚发.{0,5}先|反过来.{0,5}返回', '后发先回'),
    (r'配给|配到|串到了|搞反|说反|弄反|对应错|错配|匹配错', '错配'),
    (r'连续.{0,8}(?:超|高于|低于|满足|失败)|一直超|持续.{0,6}阈值', '持续时间'),
    (r'恢复正常|又正常|正常了.{0,4}(?:秒|分钟)|恢复了一', '恢复后'),
    (r'过期后|到期时|本期结束|计费周期结束|月底才|期末生效', '周期末'),
    (r'\b(?:end of (?:the |this )?(?:term|cycle|period)|next billing cycle|current period)\b', 'billing period'),
    (r'\b(?:now|immediately|right away)\b.{0,70}\b(?:cancel|terminat|access)', 'immediate'),
    (r'\b(?:revers\w* order|finishes? first|return(?:s|ed)? first|in a different order)\b', 'out of order'),
    (r'\b(?:in isolation|on its own|runs? alone|by itself|standalone test)\b', 'passes alone'),
    (r'\b(?:starts? again|opened again|open it again|reopens?|relaunch\w*)\b', 'reopened'),
    (r'\b(?:continuous(?:ly)?|consecutive|uninterrupted)\b.{0,40}\b(?:seconds?|minutes?|samples?|hours?)\b', 'hold duration'),
    (r'\b(?:same id|same key|same request|same operation|same event)\b', 'duplicate'),
    (r'\b(?:wrong|other|another|different) (?:person|recipient|user|window)\b', 'wrong recipient'),
    (r'\b(?:takes? effect|took effect|became effective|comes? into effect)\b', 'effective date'),
    (r'\b(?:wrong|different|another|second|separate) window\b', 'wrong window'),
    (r'\b(?:sign(?:ed|s|ing)? out|log(?:s|ged|ging)? out)\b', 'logout'),
    (r'\b(?:queue|pool|slots?)\b.{0,24}\b(?:runs? out|full|used up|blocked)\b', 'exhausted'),
    (r'\b(?:at the same time|in parallel|at once|both (?:write|take|read|save|claim|buy|reserve))\b', 'concurrent'),
    (r'\b(?:only one|last|final|remaining) (?:place|ticket|item|seat|unit|slot|copy)\b', 'remaining'),
    (r'\b(?:double click(?:ed|s|ing)?|click(?:ed|s)? twice|tap(?:ped|s)? twice|press(?:ed|es)? [a-z]+ twice)\b', 'double click'),
    (r'\b(?:response|reply|result)\b.{0,25}\b(?:never arrived|went missing|was lost|timed out)\b', 'lost response'),
    (r'\b(?:graceful(?:ly)? (?:stop|exit)|shutting down|rolling restart|terminate the server)\b', 'shutdown'),
    (r'\b(?:in progress|mid flight|inflight|unfinished)\b', 'in flight'),
    (r'\b(?:delayed|slow|late|older|previous) (?:request|reply|response|call)\b', 'late response'),
    (r'\b(?:reverts?|roll(?:ed)? back|reverting)\b', 'rollback'),
    (r'重新下发|补发|重新投递', '重新发送'),
    (r'无值|不带值|没有值|空参数|不带等号', '空参数'),
    (r'方向键|键盘导航|tab 键|按 tab', '键盘操作'),
    (r'方向键.{0,12}(?:按钮|焦点|选项)|按钮.{0,16}方向键', '焦点漫游'),
    (r'\boffset\b.{0,45}\b(?:commit|rebalance|member|generation)\b|\b(?:commit|rebalance|member|generation)\b.{0,55}\boffset\b', 'offset commit'),
    (r'不可点击|点不了|按钮.{0,6}灰|按钮.{0,6}不可用', '禁用'),
    (r'\b(?:earlier|previous|first|original|old) (?:call|invocation|run)\b', 'previous call'),
)
_EXPANSIONS = tuple((re.compile(pattern), value) for pattern, value in _EQUIVALENTS)


def expanded(text):
    original = text.partition(' | ')[0]
    return ' | '.join([text, *(value for pattern, value in _EXPANSIONS if pattern.search(original))])


# Shared features for the request and the cards, not a mapping to topic IDs.
# A feature has to coincide with other independent features to affect rank.
_SEMANTICS = {
    'consent': r'同意|拒绝追踪|不追踪|禁止追踪|opt(?:ed|ing)? (?:in|out)|consent|tracking declined|do not track|no tracking|no analytics',
    'identity': r'可识别|匿名|标识|身份|identifier|identifia|anonym|identity|fingerprint',
    'tracking': r'追踪|埋点|访问来源|跟踪|analytics|tracking|visitor (?:id|identifier|session)|telemetry',
    'compression': r'解压|压缩|gzip|brotli|compress|deflate|inflated|decompression',
    'length': r'长度|大小|字节|上限|超限|\b(?:size|bytes?|mb|gb|limit|length|cap)\b',
    'request': r'请求体|报文|请求|\b(?:request|http|body|payload|endpoint)\b',
    'window': r'窗口|窗体|主窗|\bwindows?\b|browserwindow',
    'monitor': r'外接屏|显示器|屏幕|副屏|双屏|多屏|扩展屏|\b(?:displays?|monitors?|screen|screens)\b',
    'detach': r'拔|移除|断开|脱离|断连|disconnect|detach|unplug|undock|removed',
    'geometry': r'坐标|位置|布局|屏外|尺寸|position|coordinates?|bounds|layout|off screen|dimensions?',
    'logout': r'登出|注销|退出登录|退出其他|撤销.{0,6}(?:会话|登录)|踢出|登录失效|失效范围|log(?:ged)? ?out|sign(?:ed)? out|revok|revocation',
    'device': r'其他设备|多端|本机|本设备|其他端|当前设备|另一台设备|异地|devices?|other sessions|this session',
    'session': r'登录|会话|凭证|令牌|\b(?:jwt|token|login|sessions?|credentials?)\b',
    'exclusion': r'只保留|除了|仅保留|保留当前|不影响当前|退出其他|\bexcept\b|excluding|all other|everywhere else',
    'offset': r'消费位点|位点|偏移量|\boffsets?\b|checkpoint',
    'handoff': r'重平衡|重新分配|移交|接管|接手|换代|上一代|选主|新主|主节点切换|rebalanc|took over|takeover|new owner|reassign|handoff|leader(?:ship)? change',
    'generation': r'旧成员|老成员|新成员|上一代|代次|旧代|换代|代号|\bgeneration(?:id)?\b|old (?:group )?member|previous owner',
    'consumer': r'消费者|消费组|消费服务|消费端|\b(?:consumers?|subscriber|broker|message worker|queue worker)\b',
    'commit': r'提交|落库|持久化|写入|保存|\b(?:persist\w*|write\w*|written|wrote|writing|commit\w*|save\w*)\b',
    'page': r'翻页|分页|下一页|游标|跨页|pagination|paging|cursor|next page|page boundary',
    'ordering': r'倒序|正序|顺序|乱序|按时间|排序|字节序列|先传完|\b(?:in order|out of order|order by|part order|ordering|sort|sorted|timestamp|sequence)\b',
    'loss': r'漏掉|有漏|遗漏|漏数|少了|丢失|不见了|消失|\b(?:missed|missing|lost|disappears?|vanish\w*|skipped|gaps?)\b',
    'duplicate': r'重复|两份|变成两条|两遍|两次|多一条|有重|双份|两条气泡|副本|又做了一遍|\b(?:twice|duplicates?|duplicated|two copies|double)\b',
    'message': r'消息|气泡|群聊|聊天|私信|\b(?:chat|messages?|conversation|bubbles?)\b',
    'sender': r'发送端|自己发|本人发|自己.{0,3}消息|我发|自己的|本地消息|自己发送|\b(?:own|sent by me|sender|my message|outgoing)\b',
    'pending': r'转圈|等待确认|待确认|未确认|发送中|未送达|pending|unconfirmed|spinner|awaiting',
    'echo': r'回显|回执|发送确认|长连接|实时报文|服务器推送|服务端推送|服务器返回|echo|socket|\back\b|acknowledg',
    'async': r'异步|并行|并发|同时|竞态|连续编辑|连续输入|\b(?:async|asynchronous|concurrent|simultaneous|overlap|parallel|await|promises?)\b',
    'validation': r'校验|验证器|有效性|可用性|验证规则|validator|validation|validat(?:e|ing)|is valid',
    'form': r'表单|字段|输入框|输入内容|校验用户名|\b(?:forms?|fields?|input|textbox|signup|username)\b',
    'stale': r'上一轮|旧请求|旧值|旧版本|过期|过时|早先|较早|迟到|晚到|覆盖|上一任|老主|\b(?:older|outdated|stale|previous|obsolete|delayed|slow)\b',
    'price': r'计价|价格|定价|售价|单价|调价|改价|批发价|报价|零售价|price|pricing|wholesale',
    'unit': r'计量|单位换算|计价单位|换算|(?:按|每)(?:袋|箱|盒|件|包|打|公斤|千克|升)|\buom\b|unit conversion|per unit|base unit|units of measure',
    'tier': r'数量阶梯|阶梯价|批发|起批|满量|\b(?:wholesale|price break|tiered|volume pricing|minimum quantity)\b',
    'total': r'总额|合计|汇总|总数|\b(?:sum|total|aggregate|subtotal)\b',
    'round': r'舍入|精度|小数|分摊|四舍五入|rounding|decimal|precision|fractional',
    'line': r'逐行|多行|商品行|明细|\b(?:line items?|per line|per row)\b',
    'allocation': r'分配|平分|均摊|分摊|余数|allocate|allocation|split|distribut|remainder',
    'coupon': r'优惠券|领券|券码|折扣券|voucher|coupon|promo code',
    'reservation': r'预留|预占|冻结|保留席位|\breserv(?:e|ations?|ed)\b|on hold',
    'release': r'释放|解锁|归还|释放掉|退还|\b(?:free|released?|unlock|release|returning)\b',
    'refund': r'退款|退费|冲销|退钱|refund|chargeback|credit note|\b(?:paying back|return money|issue returns|return[s]? [£$€]|money back)\b',
    'in_flight': r'在途|渠道确认前|尚未结算|待确认|\b(?:outstanding|not yet settled|before settlement|confirmation later|pending refunds?|awaiting confirmation)\b',
    'charge': r'扣款|付款|支付|收款|扣费|\b(?:paid|charge|payment|charged|billing)\b',
    'timeout': r'超时|截止|时限|预算|timeout|timed out|deadline|budget|time limit',
    'retry': r'重试|重投|重发|再次发送|反复发送|重放|\b(?:retry|retrying|retries|retried|replay|resend|redelivery)\b',
    'failure': r'错误|异常|失败|故障|报错|抛错|error|exception|failure|\b(?:fails?|failed|failing|raises?|throws?|rejects?)\b',
    'cancel': r'取消|中断|放弃|cancel|interrupted|abort',
    'lock': r'加锁|持锁|死锁|上锁|先锁|互斥|锁定|mutex|\blocks?\b|deadlock',
    'cache': r'缓存|\bcache\w*\b|redis',
    'delete': r'删除|清空|清除|删掉|撤回|作废|\b(?:clear|delete|invalidate|remove|purge|evict|retract)\w*\b',
    'queue': r'队列|排队|\b(?:queues?|queued|backlog)\b',
    'resource': r'连接池|线程池|资源|并发槽|容量|semaphore|pool|capacity|resource',
    'switch': r'切换|切到|换到|切回|switch|switched|switching',
    'resume': r'重新打开|恢复|重开|重启|restore|resume|reopen|restart|relaunch',
    'migrate': r'升级|迁移|覆盖安装|migration|migrate|upgrade',
    'compat': r'旧版|老版本|兼容|回退|旧数据|历史记录|old version|legacy|compatible|downgrade|rollback',
    'test': r'测试|用例|断言|自动化|\b(?:tests?|testing|automation|suite|testcase|specs?|assertions?)\b',
    'browser': r'浏览器|playwright|selenium|browser|cypress',
    'isolation': r'隔离|污染|单跑|单独跑|单独执行|顺序依赖|isolation|isolated|leak|passes alone|between tests',
    'tool': r'工具|函数调用|函数.{0,80}调用|调用.{0,24}函数|\b(?:tools?|function call)\b',
    'stream': r'流式|流传输|流中的|流已经开始|响应流|分块|分片|流中断|\bstream\w*|\bsse\b|chunks?',
    'parameters': r'参数|入参|请求体|arguments?|parameter|payload',
    'citation': r'引用|出处|参考标|脚注|来源页|citation|reference number|footnote',
    'search': r'检索|搜索|召回|rerank|retrieval|\brag\b|search',
    'access': r'权限|授权|无权|拒绝|越权|access|permission|authoriz|denied',
    'tenant': r'租户|跨账号|另一家|隔离域|tenant|organization|account',
    'filter': r'筛选|勾选|勾了|过滤|多选|filters?|selected',
    'url': r'链接|地址栏|网址|\b(?:url|link|querystring|query string)\b',
    'empty': r'无值|空参数|空文本|空字符串|空值|没有值|空白|\b(?:null|empty|blank|undefined)\b',
    # Timelines, resource ownership and protocol boundaries.
    'expiry': r'到期|有效期|过期|续期|\bttl\b|expir\w*|lifetime',
    'idle': r'空闲|静默|无活动|不活跃|\bidle\b|inactiv|silent',
    'absolute': r'绝对|固定上限|最长|固定截止|absolute|hard (?:cap|limit|deadline)|maximum lifetime',
    'refresh': r'刷新|续租|续约|续期|重新加载|重取|refresh|renew|refetch',
    'cleanup': r'清理|释放|销毁|回收|注销监听|\b(?:cleanup|clean up|release|dispos\w*|teardown|unregister|unwind)\b',
    'close': r'关闭|关掉|关窗|退出|结束|\b(?:clos\w*|exit|quit|ending|terminate)\b',
    'shutdown': r'停机|下线|优雅退出|停服|停止服务|shutdown|shut down|drain|sigterm',
    'acquire': r'获取锁|持有|占用|借出|取得|acquir|\b(?:holds?|holding|held|occupied|borrowed)\b',
    'connection': r'连接|断线|掉线|\b(?:connections?|disconnect\w*|reconnect\w*|socket|tcp)\b',
    'task': r'任务|作业|后台工作|\b(?:tasks?|jobs?|workers?|background work)\b',
    'lease': r'租约|续约|续租|持锁者|保活|\bleases?\b|keep ?alive|fencing',
    'former_writer': r'旧持有者|持锁进程|醒来后|旧主|上一任|\b(?:stale write|stale owner|old owner|previous leader|wakes? up|lost leadership)\b',
    'extend': r'续约|续租|延长有效期|\b(?:renewal|renewed|renewing|extend (?:a |the )?lease)\b',
    'parallel_write': r'写入者|并发写|同时.{0,6}(?:改|写|保存|读)|先后保存|后写|两个.{0,6}读到|concurrent (?:write|update)|two (?:writers|editors)|lost update',
    'read': r'读取|读到|读出|查到|\b(?:read|reads|reading|reader|fetch|fetched)\b',
    'listener': r'监听|订阅者|观察者|订阅回调|\b(?:listeners?|subscriptions?|subscribe\w*|observers?|unsubscribe\w*)\b',
    'callback': r'回调|注册处理|钩子|\b(?:callbacks?|hooks?|handlers?|register\w*)\b',
    'timer': r'定时|计时|时钟|延时|倒计时|计时器|\b(?:timers?|clock|scheduled?|ticks?|delay|countdown)\b',
    'clock': r'时间源|日期|系统时间|当天|次日|今天|午夜|时区|跨天|timezone|time zone|midnight|today|tomorrow|\bdate\b',
    'race': r'抢先|竞态|先于|抢占|反而|先到|先回|迟到|晚到|race condition|racing|arrives? (?:first|late)|finishes? (?:first|last)',
    'response': r'响应|回包|返回体|返回值|\b(?:responses?|repl(?:y|ies)|returned|return value)\b',
    'headers': r'响应头|请求头|首部|首块|已发送响应|\b(?:headers?|status line|headerssent|already sent|on the wire)\b',
    'status': r'状态码|响应码|错误码|状态改为|\b(?:status code|http status|http [2345][0-9]{2})\b',
    'body': r'正文|请求体|响应体|响应内容|数据体|\b(?:body|payload|content length|request data)\b',
    'proxy': r'代理链|代理后|反向代理|转发头|负载均衡|多级代理|\b(?:proxies|proxy|load balancer|forwarded for)\b',
    'origin': r'来自|来源地址|真实地址|真实\s*ip|客户端地址|用户\s*ip|\b(?:ip|client address|origin|source address)\b',
    'throttle': r'限流|限速|配额|节流|请求频率|\b(?:429|quota|throttl\w*|rate limit\w*)\b',
    'redirect': r'重定向|回跳|跳到|跳转|回到哪些地址|redirect|return uri|return url|return destination|land on',
    'trust': r'可信|信任|白名单|允许|外站|校验来源|\b(?:allowlist|allowed|whitelist|trusted|untrusted|registered (?:apps?|clients?|uris?)|external site)\b',
    'serialization': r'序列化|还原对象|编解码|解码|解析|json|serializ|serialis|deserializ|decod|parsing|parse',
    'schema': r'契约|字段|格式(?!化)|结构|必填|可选|\b(?:fields?|schema|contract|optional|required|properties)\b',
    'missing': r'缺失|缺少|省略|未传|没传|未提供|不存在|omitt|absent|unspecified|not provided|missing (?:field|value|property)',
    'default': r'默认|初始值|缺省|回填|\b(?:defaults?|fallback|initial value)\b',
    'increment': r'增量|部分|追加|局部|补丁|片段|\b(?:incremental|append\w*|partial|patch|delta|fragment)\b',
    'truncate': r'截断|截到|截取|裁短|裁剪|裁掉|只保留|精简|压缩历史|\b(?:truncat\w*|trim\w*|prun\w*|shorten\w*|clip\w*)\b',
    'upload': r'上传|续传|传完|\b(?:uploads?|uploaded|uploading|multipart|tus)\b',
    'download': r'下载|下完|\b(?:downloads?|downloading|downloaded|fetching)\b',
    'file': r'文件|文档|磁盘|\b(?:files?|documents?|disk)\b',
    'buffer': r'缓冲|刷盘|刷新失败|\b(?:buffers?|buffered|flush\w*)\b',
    'batch': r'一批|批次|批量|批处理|每批|条数|\b(?:batches|batch|batched|batching|bulk)\b',
    'batch_limit': r'最大条数|单次最多|批次上限|每批上限|每批最多|\b(?:maximum batch|batch size|batch limit|max batch|send threshold|(?:emit|send|export) (?:no )?more than)\b',
    'telemetry': r'遥测|链路追踪|采集器|上报|指标|\b(?:otel|opentelemetry|telemetry|metrics?|spans?|collector|traces?)\b',
    'threshold': r'阈值|上限|限制|触发|最大(?!化)|最多|超过|\b(?:threshold|triggers?|exceed\w*|maximum|limit|cap|max|more than|at most)\b',
    'alert': r'告警|报警|警报|监控规则|\b(?:alerts?|alerting|alarms?|firing|prometheus)\b',
    'duration': r'持续|连续|多长时间|计时|周期|\b(?:consecutive|continuously|duration|interval|minutes?|seconds|milliseconds|\d+ ?ms)\b',
    'notify': r'通知|推送|提醒|\b(?:notifications?|notified|notify|push|reminder)\b',
    'membership': r'成员|群组|频道|退群|被移出|成员资格|\b(?:channels?|members?|membership|left the group)\b',
    'delivery': r'发送|投递|分发|送到|收到|\b(?:delivery|deliver\w*|dispatch\w*|publish\w*|sent|send\w*|receive\w*)\b',
    'revoke': r'退群|撤权|收回|移出|撤销|权限变更|\b(?:former|revoked|removed|no longer|left the group)\b',
    'unread': r'未读|已读|角标|红点|读到第|\b(?:unread|badge count|notification badge|read receipt|mark as read|read marker)\b',
    'retraction': r'撤回|收回消息|撤掉消息|\b(?:retract\w*|unsent|unsend|message removed|deleted message)\b',
    'undo': r'撤销(?:栈|操作|编辑)|撤销时取|撤销时拿|还原操作|\b(?:undo|redo|undone|undoing)\b',
    'history': r'历史|快照|撤销编辑|回退|\b(?:history|undo|snapshot\w*|back button|older messages)\b',
    'sync': r'离线|断网|重连|重新上线|同步进度|\b(?:offline|reconnect\w*|sync|syncing|resync|synchronization)\b',
    'model': r'模型|推理|智能体|智能助手|\b(?:llm|inference|agents?|assistant|language model|model (?:stream|output|response|keeps)|chatbot)\b',
    'usage': r'用量|额度|消耗|开销|费用|计费|令牌量|\b(?:usage|costs?|tokens|billing|spend|budget)\b',
    'turn': r'一轮|轮次|上下文|对话|多轮|\b(?:turns?|context|conversation|history window)\b',
    'memory': r'记忆|偏好|遗忘|忘掉|\b(?:memory|memories|forget|preferences?)\b',
    'summary': r'摘要|压缩长|总结|\b(?:summary|summaries|summariz\w*|summaris\w*)\b',
    'chunk': r'分块|分片|切片|分段|片段|段落|片头|片尾|\b(?:chunks?|passages?|snippets?|segments?|fragments?)\b',
    'assembly': r'拼接|拼装|合成|分片合并|合并分片|\b(?:stitch\w*|concatenat\w*|assembl\w*|reassembl\w*)\b',
    'rank': r'排名|排序|重排|分数|评分|融合|\b(?:rank\w*|rerank\w*|scores?|scoring|fusion|top k)\b',
    'vector': r'向量|嵌入模型|\b(?:vectors?|embeddings?|semantic search)\b',
    'approval': r'审批|确认后|人工确认|批准|批准前|\b(?:approval|approve\w*|confirmation|human review)\b',
    'transaction': r'事务|原子|回滚|保存点|\b(?:transaction\w*|commit|savepoint|atomic\w*|rollback|roll back)\b',
    'rollback': r'回滚|回退|撤销提交|\b(?:rollback|roll(?:ed)? back|revert\w*)\b',
    'nested': r'内层|外层|嵌套|子事务|\b(?:nested|inner|outer|savepoint)\b',
    'db': r'数据库|数据表|建表|表结构|\b(?:database|sql|postgres|mysql|sqlite|database table)\b',
    'column': r'列名|新增列|增加列|必填列|一列|加列|字段名|\b(?:columns?|rename\w*|renamed field)\b',
    'row': r'每行|记录|同一行|旧行|行号|行数|\b(?:rows?|records?)\b',
    'balance': r'余额|可退|超额|\b(?:balance|remaining amount|refundable)\b',
    'invoice': r'发票|账单|出账|开票|\b(?:invoice\w*|invoicing|bills?)\b',
    'ledger': r'账本|总账|分录|借贷|记账|封账|结账期间|\b(?:ledger|debit|credit|bookkeeper|journal|accounting period)\b',
    'reversal': r'冲销|红冲|冲正|作废|抵销|抵掉|反向分录|\b(?:reversal|reverse ledger|void(?:ed|ing)?|reversing entry)\b',
    'period_close': r'封账|已结账|会计期间|过账日期|取消日|\b(?:posting date|closed period|closing (?:last|the) (?:month|period))\b',
    'manual_override': r'人工(?:覆盖|设置|修改|标记|校正)|手动(?:修改|指定|覆盖)|校正过|\b(?:manual(?:ly)? (?:assigned|set|override\w*|corrected)|human corrections?)\b',
    'correspondent': r'来函|发件人|寄件人|往来单位|通信方|\b(?:correspondent|sender|mail contacts?)\b',
    'archive': r'归档|档案|扫描件|重扫|\b(?:archived|archiving|rescan\w*|scanned documents?)\b',
    'matching': r'自动匹配|多条规则|规则冲突|重新索引|识别.{0,6}(?:单位|联系人)|\b(?:match(?:ing|es)?|resolve ties|tie break\w*)\b',
    'promotion': r'优惠|满减|促销|折扣|减免|\b(?:discount\w*|promotions?|promo|voucher)\b',
    'order': r'订单|下单|成交|\b(?:orders|ordered|order (?:line|total|status|amount|detail|item|number)|purchase)\b',
    'checkout': r'结算|收银台|购物车|\b(?:check ?out|cart|basket)\b',
    'inventory': r'库存|可售|余量|仓库预留|仓储|超卖|\b(?:inventory|stock|warehouse|oversell\w*)\b',
    'shipment': r'发货|包裹|履约|配送|出库|发运|\b(?:shipment\w*|deliveries|shipping|ship\w*|fulfil\w*)\b',
    'quantity': r'数量|件数|名额|剩余|仅剩|空位|最后一|\b(?:quantity|quantities|remaining|last item|stock level|seats?)\b',
    'renewal': r'续费|续订|套餐|会员|订阅到期|\b(?:subscription|auto renew\w*|membership|billing period)\b',
    'configuration': r'配置|设置项|环境变量|\b(?:config\w*|settings|environment|profile)\b',
    'share': r'共享|分享|\b(?:sharing|shared|share|public link)\b',
    'dependency': r'依赖|引用|调用方|调用者|模块|\b(?:dependencies|dependency|depends|modules?|imports?|package)\b',
    'cycle': r'循环依赖|绕回|回路|反过来|环形|互相引用|\b(?:cycle|circular|cyclic|depends back|loop back)\b',
    'injection': r'注入|构造|实例化|替身|\b(?:injection|inject\w*|construct\w*|mocks?|instantiate\w*|factory)\b',
    'lifetime': r'作用域|单例|存活|生命周期|复用|\b(?:scope\w*|lifetime|singleton|reuse\w*|lifecycle)\b',
    'array': r'数组|向量容器|\b(?:arrays?|foreach|array map|vectors?)\b',
    'iterate': r'遍历|迭代|循环中|逐行|\b(?:iteration|iterat\w*|for each|foreach|loop|each element)\b',
    'await': r'等待|等.{0,6}答复|异步操作|还没结束|尚未完成|\b(?:wait\w*|await\w*|join|promises?|finishe[ds])\b',
    'pointer': r'指针|引用失效|重新分配内存|容器扩容|\b(?:pointers?|references?|reallocation|reallocate)\b',
    'ownership': r'借用|拥有|所有权|生命周期|\b(?:borrow\w*|owned|ownership|lifetime)\b',
    'error_type': r'异常类型|原类型|包装|抛异常|关闭异常|捕获|受检异常|\b(?:catch|throw\w*|raised|exception\w*|wrapped|wrapping)\b',
    'secondary_error': r'同时失败|关闭异常|原始错误|二次错误|原异常|\b(?:also throws?|suppressed|original (?:exception|error)|secondary (?:exception|error)|another exception)\b',
    'assert': r'断言|预期值|报告通过|\b(?:assert\w*|expect\w*|verdict|pass(?:es|ed)?)\b',
    'fixture': r'夹具|测试环境|初始化失败|前置|准备阶段|\b(?:fixtures?|setup|beforeall|beforeeach|teardown)\b',
    'skip': r'跳过|漏跑|未执行|没有运行|未运行|\b(?:skipped|skip|never ran|not run|did not run|no tests)\b',
    'draft': r'草稿|未保存|尚未提交|还没保存|没保存|\b(?:drafts?|unsaved|edits?|uncommitted|dirty)\b',
    'rotation': r'旋转|转屏|横屏|竖屏|横竖|\b(?:rotate\w*|rotation|orientation|landscape|portrait)\b',
    'render': r'渲染|重绘|重组|\b(?:render\w*|recomposition|recompose\w*|hydration|hydrate\w*)\b',
    'mount': r'页面|组件|视图|\b(?:view|components?|unmount\w*|mount\w*|screens?)\b',
    'background': r'后台|前台|挂起|\b(?:background|foreground|suspend\w*)\b',
    'thread': r'主线程|工作线程|主循环|主进程|\b(?:threads?|main loop|event loop|main process|renderer)\b',
    'block': r'卡住|阻塞|无响应|卡顿|卡死|\b(?:block\w*|frozen|freezes?|hangs?|unresponsive)\b',
    'image': r'头像|图片|图像|缩略图|\b(?:avatars?|images?|thumbnails?|pictures?)\b',
    'scroll': r'滚动|滑动|滑出|划出|滑到|\b(?:scroll\w*|scrolling|swipe\w*)\b',
    'list': r'列表|一行|行号|表格|下标|\b(?:lists?|table view|cells?|recyclerview|uitableview\w*|index)\b',
    'move': r'拖动|拖拽|移动|重排|换位|交换|\b(?:reorder\w*|drag\w*|swap\w*|move[ds]?)\b',
    'keyboard': r'键盘|按键|快捷键|热键|回车|\b(?:keyboard|keystroke|hotkey|tab key|shortcut|enter key)\b',
    'focus': r'焦点|聚焦|失焦|\b(?:focus\w*|tabindex|tabbing|next tab)\b',
    'focus_target': r'控件消失|移除.{0,6}(?:焦点|按钮)|\b(?:button|control|element|link) (?:vanish\w*|disappear\w*|is removed)\b',
    'modal': r'模态|弹窗|弹框|对话框|\b(?:dialogs?|modals?|popups?)\b',
    'hidden': r'隐藏|不可见|看不到|不可访问|\b(?:hidden|invisible|aria hidden|not visible)\b',
    'navigation': r'路由|导航|页面跳转|后退|返回栈|系统返回|返回确认|\b(?:navigation|navigate\w*|router|routes?|back button)\b',
    'guard': r'守卫|访问检查|权限检查|访问校验|\b(?:guards?|access check|permission check)\b',
    'superseded': r'另一条导航|下一次导航|跳转竞态|\b(?:next navigation|late approval|newer route|new navigation)\b',
    'confirmation': r'确认时|返回确认|确认框|确认弹窗|询问是否|等待答复|答复期间|\b(?:confirmation|prompt|confirm\w*|dismiss\w*)\b',
    'viewport': r'全屏|最大化|还原窗口|窗口尺寸|\b(?:maximi[sz]\w*|fullscreen|full screen|window size|restore bounds)\b',
    'merge': r'合并提交|合并前|合并请求|合并分支|\b(?:merge|merging|pull requests?|merged)\b',
    'revision': r'目标分支|提交号|版本号|目标head|\b(?:revision|branch head|head sha|merge base|commit id|commit hash)\b',
    'checked_error': r'受检异常|受查异常|\b(?:checked exceptions?|checked \w+exception|unchecked exception|runtimeexception|rollbackfor)\b',
    'grouping': r'分组|同组|聚合周期|\b(?:groups?|grouping|grouped|aggregation)\b',
    'initial': r'首次|第一条|首条|首发|第一次|\b(?:initial|first)\b',
    'permission': r'私有|可见性|角色|成员资格|\b(?:private|visibility|roles?|membership)\b',
    'plugin': r'插件|扩展宿主|\b(?:plug ?ins?|extensions?)\b',
    'bridge': r'桥接|子框架|子帧|\b(?:bridge|ipc|iframe|preload|webview|renderer)\b',
    'multiwrite': r'两处更新|两步|两笔写|两条写|两个.{0,5}写入|双写|各自提交|第二步|第二个写|\b(?:multiwrite|multi step|multi table|second write|two updates|separate transactions)\b',
    'partial_failure': r'全有或全无|要么.{0,12}要么|一半成功|只.{0,3}第一步|后一步|第二步失败|中途失败|部分成功|\b(?:all or nothing|partially|partial (?:failure|write|success)|halfway|just the first|only the first)\b',
    'competing': r'两端都|各自保存|两个成功|两[人位个].{0,12}都|争抢|抢购|竞争最后|\b(?:two (?:buyers|workers|users|clients|requests)|both (?:win|finish|succeed|claim)|competing|oversell\w*)\b',
    'scarce': r'仅剩|最后一|只剩|仅有的?一个|\b(?:last|one|single) (?:slot|seat|ticket|unit|item|place)\b',
    'invalid': r'不合法|参数错误|无效参数|永久拒绝|永久失败|\b(?:400|403|422|permanent|invalid|malformed|non retryable|bad request)\b',
    'timed_wait': r'固定等待|睡眠|延时等待|\b(?:sleeps?|slept|wait(?:ing)? (?:for )?\d+|fixed delay|waitfortimeout)\b',
    'policy': r'政策|规则|约定|资格|业务判断|\b(?:policy|policies|rules?|eligibility|business logic)\b',
    'effective': r'生效|签约|承诺时|追溯(?:适用|调整|计费)|\b(?:effective|takes? effect|at signing|retroactiv\w*|grandfather\w*)\b',
    'past': r'历史订单|旧单|历史价格|旧规则|上周|昨天|签约|\b(?:yesterday|past|historical|at the time|existing orders|original price)\b',
    'hop': r'首跳|下一跳|次跳|第二跳|上游|下游|调用链|\b(?:hop|downstream|upstream|rpc|grpc)\b',
    'module': r'模块|组件|公共包|共享包|\b(?:modules?|packages?|components?)\b',
    'layer': r'界面|跨层|控制器|业务层|服务层|展示层|存储层|\b(?:layers?|controllers?|presentation|ui|domain)\b',
    'bypass': r'直达|绕过|跨层|旁路|直接访问|直接调用|\b(?:bypass\w*|direct(?:ly)?|skip\w*|violation)\b',
    'storage': r'存储|数据源|仓储|持久层|数据层|\b(?:repo|repositories|repository|storage|persistence|orm|dao)\b',
    'separate': r'相互独立|分别调整|独立调整|仅改|只改|只调|单独修改|互不影响|\b(?:separate|independently|independent|decouple\w*)\b',
    'routing': r'路径|路由|匹配规则|\b(?:paths?|matches|match|routes?|routing|endpoints?)\b',
    'method': r'请求方法|方法不符|方法不允许|\b(?:405|http method|request method|get and post|post and get)\b',
    'start': r'启动|冷启|打开应用|首次加载|初始化|\b(?:launch\w*|startup|starts?|starting|initializ\w*|boot)\b',
    'process': r'进程|实例|常驻|\b(?:process(?:es)?|instances?|already running)\b',
    'active': r'已运行|前台|唤起|重复启动|再次启动|\b(?:active|activation|already running|foreground|second instance)\b',
    'build': r'编译|打包|构建|生产包|开发服务器|\b(?:build|bundl\w*|compil\w*|vite|production build|dev server)\b',
    'asset': r'静态资源|图标|资源文件|\b(?:assets?|icons?|static files?)\b',
    'registration': r'注册|订阅回调|登记|\b(?:register\w*|registration|subscribe\w*)\b',
    'input_method': r'输入法|拼音|组字|选字|候选字|上屏|\b(?:ime|composition\w*|composing|input method)\b',
    'evidence': r'断言|用例|汇总显示|漏跑|子项|具名测试|\b(?:subtests?|test cases?|assertions?|test results?|reporter)\b',
    'type': r'类型|布尔|整数|\b(?:types?|boolean|bool|integer|strictint|strictly typed|typed)\b',
    'version': r'版本|新版|旧版|旧读者|老客户端|\b(?:versions?|older client|newer server|backwards? compatible)\b',
    'function': r'函数|调用者|调用方|\b(?:function|caller|calling|method)\b',
    'branch': r'分支|联合类型|穷举|\b(?:branches|branch|switch|union|exhaustive|variant)\b',
    'copy': r'复制|副本|快照|共享引用|\b(?:copies|copied|copy|clon\w*|snapshots?)\b',
    'mutate': r'改写|修改|变更|变化|改变|不可变|跟着变|\b(?:mutat\w*|mutable|immutable|modif\w*|change[ds]?|alter\w*)\b',
}
_FEATURES = {name: re.compile(expr, re.ASCII) for name, expr in _SEMANTICS.items()}


def concepts(text, keys=None):
    return {key for key in (_FEATURES if keys is None else keys) if _FEATURES[key].search(text)}


def contains(text, phrase):
    # ASCII identifiers must be whole tokens; CJK need not be space separated.
    if not phrase:
        return False
    start = text.find(phrase)
    while start >= 0:
        end = start + len(phrase)
        left = text[start - 1:start] if start else ''
        right = text[end:end + 1]
        if not ((phrase[0].isascii() and left.isascii() and left.isalnum()) or
                (phrase[-1].isascii() and right.isascii() and right.isalnum())):
            return True
        start = text.find(phrase, start + 1)
    return False


def independent(words):
    result = []
    for word in sorted(words, key=lambda s: (-len(s), s)):
        if not any(word in other or word in _forms(other) for other in result):
            result.append(word)
    return result


_ASCII = re.compile(r'[a-z][a-z0-9]{2,}')
_HAN = re.compile(r'[一-鿿]{2,}')
_COMMON = frozenset('the and for are was were will would can could have has had does how what which when '
                    'where why from with into this that these those our its their one out not but then than '
                    'after before more most only also new old each other should using use all any between '
                    'another about without through while under over been during them there some like '
                    'many much few large small need needs needed give please help tell enough can may might '
                    'someone something anything person people want wants make makes way good better best'.split())


def fragments(text, *, chinese, english):
    # Adjacent Han characters need no dictionary. Keep Latin identifiers whole.
    parts = set()
    if chinese:
        parts.update(s[i:i+2] for s in _HAN.findall(text) for i in range(len(s)-1))
    if english:
        parts.update(_ASCII.findall(text.lower()))
    return parts - _COMMON


def distinct_clues(words, frequency):
    # Adjacent pairs from one short Chinese word and inflections of a single
    # English verb must not masquerade as independent evidence.
    clues = []
    for word in sorted(words, key=lambda w: (frequency[w], w)):
        if frequency[word] > 32 or len(clues) == 5:
            break
        if word.isascii():
            if len(independent([word, *clues])) <= len(clues):
                continue
        elif any(w[0] == word[-1] or w[-1] == word[0] for w in clues):
            continue
        clues.append(word)
    return clues
