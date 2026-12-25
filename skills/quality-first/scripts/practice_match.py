"""Offline bilingual shortlist. Topic relevance comes before stack proximity."""
from collections import Counter
from dataclasses import dataclass, replace
import re

from boundary import require
from practice_analogy import LANGUAGES, TEST_TOPICS, _overlap, comparisons, explicit_scope, rank
from practice_catalog import ROOT, document
from practice_terms import concepts, contains, distinct_clues, expanded, fragments, independent, normalize, searchable


def vocabulary():
    data = document(ROOT / 'vocabulary.json')
    require(isinstance(data, dict) and data.keys() == {'concepts', 'findings', 'guides', 'routes'})
    require(data['concepts'].keys() == data['routes'].keys())
    require(set(data['findings'].values()) <= data['routes'].keys())
    for table in ('concepts', 'routes'):
        for words in data[table].values():
            require(isinstance(words, list) and all(isinstance(w, str) and w.strip() for w in words))
    for guide in data['guides'].values():
        require(re.fullmatch('[a-z][a-z-]*', guide) and (ROOT.parent / (guide + '.md')).is_file())
    return data


@dataclass(frozen=True)
class Query:
    text: str
    topic: str
    stacks: frozenset
    signals: frozenset
    concepts: dict
    explicit: frozenset
    scope: frozenset
    testing: bool


def _intent(profile, task, topic, stacks, findings, vocab):
    text = searchable(task)
    topic = normalize(topic)
    require(all(f in vocab['findings'] for f in findings))
    explicit = frozenset(vocab['findings'][f] for f in findings)
    labels = frozenset(stacks).union(*(profile[k] for k in ('languages', 'frameworks', 'platforms', 'stores')))
    signals = frozenset(profile['signals'])
    concepts = {}
    for name, terms in vocab['concepts'].items():
        aliases = {normalize(t) for t in terms}
        # A concept ID is not necessarily a safe free-text alias: the English
        # word "order" also occurs in sorting, protocol ordering and prose.
        if (name in explicit or topic in aliases | {name} or normalize(task) == name
                or any(contains(text, word) for word in aliases)
                or (not text and not topic and signals & (aliases | {name}))):
            concepts[name] = vocab['routes'][name]
    testing = bool(_TEST.search(text) or 'test' in concepts or 'fixtures' in concepts)
    return Query(text, topic, labels, signals, concepts, explicit, explicit_scope(text, stacks), testing)


_TEST = re.compile(r'测试|用例|断言|验证|单测|集成测|复现|回归|测一下|怎么测|假时钟|替身|夹具|覆盖率|打桩|自动化|'
                   r'\b(?:tests?|testing|pytest|unittest|junit|xctest|xcuitest|playwright|jest|vitest|espresso|'
                   r'assert|assertion|mock|fixture|flaky|verify|prove|simulate|e2e|reproduce|regression|automation)\b')
_AMBIGUOUS = frozenset('allow check client clear closed company conflict device eager event fee file group head '
                       'history job launch map matching move multiple owner pending private project protocol result '
                       'role rules section sequence sharing split state status take team user visit watch '
                       'index match capture access register default query schema table visitor 取消'.split())
_SERVICE_REQUEST = re.compile(
    r'\b(?:find|choose|recommend|suggest|looking for)\b.{0,40}\b(?:app|program|utility|software|tool)\b|'
    r'\b(?:outline|plan|organize|prepare|design)\b.{0,40}\b(?:workshop|lecture|party|course|syllabus|event)\b|'
    r'\bhow (?:to|can i|do i) (?:find|get|check|configure|change)\b.{0,48}\bmy (?:home |own )?\w+|'
    r'\bhow (?:do|can) i (?:cancel|book|reserve|change) (?:the |a |my )?(?:flight|reservation|booking|ticket)\b|'
    r'(?:怎么|如何)(?:改成|换成|设成|设置为|改为|换为)|(?:推荐|找)(?:一款|一个).{0,16}(?:应用|工具|软件)|'
    r'手工.{0,20}(?:登记|清点|记录|填表)|(?:整理|列|做|准备|拟).{0,20}(?:交接单|交接表|登记表|清点表|购物清单)|'
    r'\b(?:recommend|suggest|choose|find)\b.{0,40}\b(?:conference|restaurant|hotel|lecture|book|laptop)\b|'
    r'\b(?:conference|restaurant|hotel|lecture|book)\b.{0,24}\b(?:recommend|visit|attend)\b|'
    r'\bhow many (?:bytes|pixels|bits|inches|centimeters|kilograms)\b|'
    r'\b(?:how (?:do|can|should) i (?:cancel|change|renew|reset|track|return|claim|upgrade) my|'
    r'how (?:long|much|many) (?:is|are|will|does|do|should)|where (?:is|can i find) my|'
    r'(?:cancel|renew|refund|track|reset|check) my (?:order|password|subscription|payment)|'
    r'(?:convert|change|turn) (?:this|the) .{0,30}(?:upper|lower)case|'
    r'(?:help me |please )?(?:write|draft|compose) .{0,40}(?:request|apology|letter|invitation|email|reply|review))\b|'
    r'申请书|招聘启事|起个名字|(?:转换|改|变|转)成(?:大写|小写)|多少钱|几天到账|多久能收到|能退钱吗|怎么退订|怎么申请(?:退货)?退款|'
    r'(?:替我|帮我|请给我).{0,12}(?:订购|买一|算一算|发一封|写封|写个.{0,16}模板|列一份.{0,12}清单)')
_ENGINEERING = re.compile(r'实现|排查|并发|故障|源码|接口|测试|数据库|异常|代码|复现|\b(?:api|code|implement|debug|test|database|function|crash|concurrency)\b')
_REPORT_QUERY = re.compile(r'\b(?:query|sql|report)\b.{0,60}\b(?:count|total|average|sum|number of|group by)\b|'
                           r'\b(?:count|average|sum|total)\b.{0,45}\b(?:by|grouped|per)\b.{0,32}\b(?:query|report|week|month|year|day)\b|'
                           r'(?:写|生成).{0,8}(?:sql|报表).{0,32}(?:汇总|统计|求和|分组)')
_COPY = re.compile(r'翻译(?:为|成|一下)|改成英文|换成英文|这[几一二三四五六]个字|文案润色|只改文案|写首诗|'
                   r'\b(?:write|prepare|print|draft)\b.{0,40}\b(?:directions|badges?|name tags?|place cards?|itinerary)\b|'
                   r'(?:怎么|如何)(?:读音|念|发音|读这个词)|(?:标|写|注明|标注).{0,6}(?:读音|拼音|音标)|谐音梗|押韵|'
                   r'(?:写|拟|想|编|起草|润色|改写)(?:一|几|个|条|段|封|首|句).{0,26}(?:短信|文案|贺词|口号|祝词|邀请|微信|便条|纸条|催款函|催促信)|'
                   r'写(?:一?条|一?则).{0,12}消息(?:给|让|提醒|问|催|说)|'
                   r'\b(?:pronounc\w*|pronunciation|which spelling|how (?:to|do (?:i|you)) spell|rhyming|punctuation|capitalization)\b|'
                   r'\b(?:write|send|compose|suggest|draft|brainstorm|rewrite)\b.{0,40}\b(?:note|follow up|reminder|title|toast|speech|invitation|message to|greeting|verse|rhyme|reply to)\b|'
                   r'(?:代写|撰写|写个|想个|取个|拟个|拟一|改写|起个|编一|写两句|写几句).{0,48}(?:标题|广告|标语|宣传|口号|文案|短句|邮件|邀请|开场白|祝福)|'
                   r'\b(?:write|suggest|rewrite|draft|compose|brainstorm|shorten|polish|generate)\b.{0,48}'
                   r'\b(?:headline|subtitle|copywriting|caption|tagline|joke|blurb|tweet|slogans?|catchphrase|greeting|announcement|release notes|newsletter|blog post)\b|'
                   r'\b(?:wording of|improve the wording|polish the text|proofread|fix the spelling)\b|'
                   r'(?:对话标题|页面标题|标题文字|按钮文案|提示文案|按钮文本|提示语).{0,48}(?:改成|改为|换成|换为)|'
                   r'\b(?:catchy name|names? for (?:our|my)|rename (?:the )?(?:button|heading|title)|'
                   r'(?:only (?:change|update|edit)|revise|rewrite|rephrase) (?:the )?(?:button |label )?(?:text|wording|copy)|'
                   r'(?:crop|retouch|recolo[u]?r) (?:it|the (?:photo|image|picture))|without changing (?:the )?(?:logic|flow|behaviou?r))\b|'
                   r'(?:标题|标语|海报|宣传语|通知文案).{0,20}(?:措辞|改写|更生动|更吸引|语气)|'
                   r'(?:绘制|设计|画个|画一|画.{0,8}的).{0,20}(?:图标|插画|海报|徽标|封面)|'
                   r'文案改|文案换|仅改字|只改字|只改颜色|换个颜色|调一下颜色|改为蓝色|改成红色|只换图标|改个名字|'
                   r'改个标题|只改标题|纠正拼写|错别字|字面意思|写个故事|用一句话|摘要一下|'
                   r'(?:撰写|写一段|写一份).{0,120}(?:文案|宣传|说明|摘要|简介|介绍|通知稿|邮件|报告|文章|诗|祝福语)|'
                   r'\b(?:summari[sz]e|paraphrase|translate|proofread|typo|grammar|tagline|slogan|rename the label)\b|'
                   r'改错别字|修正错别字|替换文案|改一下文案|字号|字体颜色|按钮颜色|标题颜色|调整字距|'
                   r'\b(?:fix (?:a |the )?typo|spelling only|translate into)\b|'
                   r'^(?:please |just |only |can you )*(?:change the colou?r|change the font size)\b|'
                   r'^(?:请|帮忙|帮我|只|please )*(?:翻译|润色|写诗|写一首|写一篇|写一封|改写文案|translate\b|proofread\b|polish\b)|'
                   r'(?:写|整理|起草|生成|总结|转发)(?:一份|一下)?(?:会议纪要|邮件|邀请函|文案|新闻稿|周报)|'
                   r'\b(?:draft|write|compose|polish|rewrite) (?:a |an |the )?(?:letter|email|e mail|story|invitation|memo)\b|'
                   r'\b(?:poem|haiku|birthday greeting|no behaviou?r changes|copy only|wording only)\b')


_DEVELOP = re.compile(r'^(?:(?:请|帮我|先|再|还要|同时)\s*)*(?:修复|排查|实现|调试|重构|复现|验证|给.{1,16}加测试)|'
                      r'^(?:(?:please|also|then|can you|help me) )*(?:debug|fix|implement|refactor|reproduce|test|diagnose|verify)\b')
_HAN_PAIR = re.compile('[一-鿿]{4}')


def _non_engineering(text):
    original = text.partition(' | ')[0]
    if _COPY.search(original) or (_SERVICE_REQUEST.search(original) and not _ENGINEERING.search(original)):
        # Writing can be an output constraint on a separate engineering task.
        # A technical noun inside the requested copy is not such a task.
        clauses = re.split(r'[。！？；，,;!?]|\.\s+', original)
        return not any(_DEVELOP.match(part.strip()) and not _COPY.search(part) for part in clauses)
    return bool(_REPORT_QUERY.search(original) and not concepts(original).intersection(
        {'failure', 'duplicate', 'loss', 'stale', 'round', 'validation', 'timeout', 'isolation', 'access'}))


def _clues(card, query):
    topic = normalize(card['topic'])
    labels = set(card['stacks'])
    named = {t for t in labels if len(t) > 1 and contains(query.text, normalize(t))}
    related = {key for key, topics in query.concepts.items() if card['topic'] in topics}
    words = {normalize(t) for t in card['terms']} | {topic}
    words -= {normalize(t) for t in labels} - {'csv', 'rag', 'json', 'subscription'}
    if not named:
        words -= _AMBIGUOUS
    hits = {word for word in words if contains(query.text, word) or word == query.topic}
    # Chinese action–object labels often appear with the verb first in a
    # request. Require both full halves, close together, not just two bigrams.
    if query.text and not query.topic:
        original = query.text.partition(' | ')[0]
        for term in words - hits:
            if len(term) != 4 or term.isascii() or term[:2] not in original or term[2:] not in original:
                continue
            left, right = term[:2], term[2:]
            if _HAN_PAIR.fullmatch(term) and abs(original.index(left) - original.index(right)) <= 8:
                hits.add(term)
    return hits, related, named, labels & query.stacks


def _rank(card, query):
    topic = normalize(card['topic'])
    direct, related, named, same = _clues(card, query)
    if not direct and not related:
        return None

    exact = topic == query.topic or topic in query.explicit
    # Reward several independent clues, not many overlapping spellings of one.
    longest = max(map(len, direct), default=0)
    keywords = independent(direct)
    distinct = len(keywords)
    # A specific topic or several independent terms beat a generic stack hit.
    score = (40 * exact + 9 * min(3, distinct) + min(8, longest) + 7 * min(3, len(related))
             + 7 * min(2, len(named)) + 5 * min(2, len(same)) + 3 * bool(related & query.signals))
    if related:
        score += max(4 - min(4, query.concepts[name].index(card['topic'])) for name in related)
        # A direct phrase that joins two concepts is stronger than two loose
        # words in an analogy (e.g. payment webhook vs a new payment request).
        if any(query.concepts[key][0] == card['topic'] for key in related) and (not direct or len(related) > 1):
            score += 10
    if card['level'] in ('verified', 'practice'):
        score += 2
    if named and distinct >= 2:
        score += 6
    why = dict(terms=keywords[:3], concepts=sorted(related)[:4], stacks=sorted(same | named)[:4])
    return score, why


# Each row requires the named subject AND the failure/action. Earlier rows
# distinguish a change of state from retrying delivery of the same event.
_MECHANISMS = (
    ('order-late-payment-transition', r'支付|付款|收款|\bpayments?\b', r'迟到|迟来|关单|订单已关闭|取消单|晚到|late (success|payment)|after (closure|cancel)'),
    ('webhook-delivery', r'回调|回执|通知|webhook|callback', r'投递|入账|到账|验签|重投|重复扣|redeliver|posted twice|credited twice'),
    ('woocommerce/woocommerce:order-refund', r'退款|退差价|refund', r'库存|回补|入库|stock|inventory'),
    ('payment-idempotency', r'购买|扣款|支付|付款|扣钱|\b(?:pay|payments?|charged?)\b', r'多扣|扣两|扣了两|重复点击|扣多|双扣|charged twice|double charge|double click'),
    ('host-ejection', r'节点|实例|供应商|上游|后端池|upstream|provider|\bhost\b', r'摘除|摘掉|连带|也.{0,3}停|全.{0,4}熔断|最后.{0,4}可用|eject|healthy .{0,18}(blocked|removed)'),
    ('inference-stop-propagation', r'模型|推理|生成回答|\b(?:llm|inference|model)\b', r'断开|关闭连接|仍在生成|还在生成|仍在计费|disconnect|keeps generating'),
    ('export', r'\bcsv\b|导出', r'尾行|末行|尾部|缓冲|截断|最后一行|truncat|flush|last row'),
    ('consumer-ack-window', r'队列|消费者|消息|queue|consumer', r'确认丢失|未确认|重复消费|重投|ack.{0,15}lost|before ack'),
    ('independent-policy-thresholds', r'运费|shipping', r'折扣|满减|优惠|discount'),
    ('stale-cache-refill', r'缓存|\bcache\b', r'旧值|回填|失效后|又变回|\bstale\b|refill'),
    ('tenant-read-scope', r'租户|tenant', r'越权|隔离|串数据|跨租户|other tenant|another tenant'),
    ('caller-rate-isolation', r'租户|tenant|调用方', r'限流|流量限制|rate limit|throttl'),
    ('transaction', r'嵌套事务|nested transaction|savepoint|保存点', r'回滚|rollback|通知|notify'),
    ('commit-before-notify', r'事务|transaction', r'回滚.{0,10}通知|通知.{0,10}回滚|before commit|notification.{0,20}rollback'),
    ('conditional-row-update', r'编辑|更新|保存|edit|save', r'覆盖.{0,6}(修改|更改)|同时改|lost update|overwrite each other'),
    ('rollback-after-schema-change', r'降级|回退|旧版|rollback|downgrade', r'新数据|新字段|新格式|new (schema|column|data)'),
    ('tool-result-binding', r'工具|\btools?\b', r'乱序|返回顺序|串了|错配|out of order|wrong call'),
    ('shutdown-job-drain', r'停机|关机|停服|shutdown|shut down', r'队列|后台任务|queued|jobs'),
    ('subscription-termination', r'订阅|续费|续订|会员|\b(?:subscription|membership|subscriber)\b',
     r'立即终止|取消.{0,12}(?:立刻|立即|生效时间)|(?:立刻|立即).{0,8}取消|\bcancel\w*.{0,55}(?:billing period|end of|immediately|right away)\b'),
)


_WEAK_PARTS = frozenset('type types value values code codes current time change changed changes map '
                        'name names data first original target user object device service item method result '
                        'model client request mobile server state text index row count '
                        '应用 设备 结果 数据 文件 类型 服务 变化 现在 用户 这次 对齐 比例 更新 记录 时间'.split())


def _semantic_support(pool, query):
    # Count each concept once per source, regardless of the number of aliases.
    # A match in the question itself carries more weight than one in the probe.
    intent = concepts(query.text.partition(' | ')[0])
    if len(intent) < 2:
        return {}
    matches, frequency, question_frequency = {}, Counter(), Counter()
    for card in pool:
        terms = (*card['objects'], *card['events']) if 'kind' in card else card['terms']
        question = concepts(card['ask'].casefold(), intent)
        question_frequency.update(question)
        labels = ' '.join((normalize(card['topic']), *terms)).casefold()
        primary = question | concepts(labels, intent - question)
        frequency.update(primary)
        if len(primary) >= 2:
            matches[card['id']] = question, primary, card
    result = {}
    for key, (question, primary, card) in matches.items():
        rare = {k for k in primary if frequency[k] <= 15}
        # A named technology only resolves a matching action. Ambient project
        # labels and generic language names are not evidence of that action.
        technologies = {s for s in card['stacks'] if len(s) > 2 and s not in LANGUAGES
                        and contains(query.text, normalize(s))}
        named = bool(technologies and question and (rare or len(technologies) >= 2))
        if not question or (not named and not rare and len(question) < 3):
            continue
        detail = concepts(card['probe'].casefold(), intent)
        # Two incidental nouns can reinforce a lexical match but cannot open
        # a new route. Prefer a specific combination in the original problem.
        if len(primary) < 3 and len(question) < 2 and not named:
            continue
        # Distinctive evidence should be in the question, not merely in a
        # long list of synonyms. Keep incidental labels as a small tie-break.
        strength = sum(16 if k in rare else 11 if frequency[k] <= 40 else 6 for k in question)
        strength += min(12, 4 * len(primary - question)) + min(6, 3 * len(detail - primary)) + 14 * named
        # A distinctive action in the short question is stronger than the
        # same technical noun repeated across a long exercise and alias list.
        specificity = min(question_frequency[k] for k in question)
        strength += 40 if specificity == 1 else 20 if specificity == 2 else 10 if specificity <= 15 else 0
        if specificity <= 2 and any(question_frequency[k] == specificity for k in question & detail):
            strength += 16
        if len(rare & question) >= 2 and len(rare & question & detail) >= 2:
            strength += 12
        strength += 3 * min(3, len(question & detail))
        strong = (named and (len(primary) >= 3 or len(question & rare) >= 2)
                  or len(question) >= 3 and (bool(rare) or min(frequency[k] for k in question) <= 35)
                  or len(question) >= 2 and len(primary) >= 3 and (len(rare) >= 2 or len(primary) >= 5))
        labels = sorted(primary, key=lambda k: (k not in question, frequency[k], k))
        result[key] = strength, labels, strong
    return result


def _corroborate(pool, query, ranked, direct):
    original = query.text.partition(' | ')[0]
    length = len(re.findall(r'[一-鿿]|[a-z0-9]+', original))
    if length < 8 or (length < 16 and any(score >= 35 and 'kind' not in card for score, card, _ in ranked)):
        return ranked
    # Eligibility changes with the platform, but the rarity of a symptom in
    # the public library must not change just because a platform was named.
    semantic = _semantic_support(pool, query)
    pool = [card for card in pool if 'kind' not in card or (
        (card['topic'] not in TEST_TOPICS or query.testing) and _overlap(card, query) is not None)]
    if length < 16 and not semantic:
        return ranked
    chinese = bool(re.search('[一-鿿]', original))
    english = bool(re.search('[a-z]{3}', original))
    wanted = fragments(query.text, chinese=chinese, english=english)
    if len(wanted) < 2:
        return ranked

    # Compute document frequency only for the requested fragments. Never cache
    # a task or publish its unmatched words. The sources here are public cards.
    def matching(text):
        return fragments(text, chinese=chinese, english=english) & wanted

    freq = Counter()
    evidence = {}
    for card in pool:
        if 'kind' in card:
            terms = (*card['objects'], *card['events'], *card['aliases'][0], *card['aliases'][1])
        else:
            terms = card['terms']
        material = ' '.join((normalize(card['topic']), card['ask'], card['probe'], *terms))
        words = matching(material)
        if words:
            freq.update(words)
            evidence[card['id']] = words

    # In a detailed request a single noun can be incidental. Keep terse
    # lookups, explicit intent, and established object/action pairs intact.
    previous = {card['id']: (score, why) for score, card, why in ranked}
    result = []
    for card in pool:
        key = card['id']
        score, why = previous.get(key, (0, None))
        support_score, supporting, strong = semantic.get(key, (0, [], False))
        semantic_only = not why and strong
        if semantic_only:
            score = 18
            why = dict(terms=[], concepts=supporting, stacks=sorted(query.stacks.intersection(card['stacks']))[:4])
            if 'kind' in card:
                why.update(objects=[], events=[])
        if not strong:
            if not why or not why['terms']:
                support_score, supporting = 0, []
            elif length >= 16:
                support_score = min(support_score, 18)
        if length < 16:
            if why:
                if supporting:
                    why['concepts'] = supporting[:4]
                result.append((score + support_score, card, why))
            continue
        words = evidence.get(key, ())
        clues = distinct_clues(words, freq)
        if why and 'kind' in card:
            # An accessory or format mentioned in passing is not evidence of
            # an application lifecycle, pricing or error-handling problem.
            objects, events = set(why['objects']), set(why['events'])
            if (objects and objects <= _WEAK_PARTS | {'手机', 'phone', 'tablet'}
                    and not why['stacks'] and not objects.intersection(card['objects']) and len(events) < 2):
                continue
            if objects and events:
                score += min(12, sum(max(0, 8 - freq[w]) for w in clues if w in objects | events))
                # Concrete multi-word objects and actions beat two accidental
                # matches such as 'background' and 'window' from another task.
                score += 9 * sum(any(' ' in term for term in side) for side in (objects, events))
        # A pair can strengthen an existing match. Introducing a reference
        # requires a third clue; comparisons also need both sides of the action.
        if len(clues) >= (2 if why else 3) and freq[clues[0]] <= 4 and freq[clues[1]] <= 8:
            support = sum(8 if freq[w] <= 4 else 5 for w in clues)
            if why:
                # A concept-only recovery has already counted the public
                # description. Do not count that same description twice.
                score += min(12, support) if strong else support
            else:
                if len(set(clues) - _WEAK_PARTS) < 2:
                    continue
                same = sorted(query.stacks.intersection(card['stacks']))
                score = 10 + support + 5 * bool(same)
                why = dict(terms=clues[:3], concepts=[], stacks=same[:4])
                if 'kind' in card:
                    if direct.get(card['inspiredBy'], 0) >= 25:
                        continue
                    objects = matching(' '.join(card['objects'] | card['aliases'][0]))
                    events = matching(' '.join(card['events'] | card['aliases'][1]))
                    why.update(objects=[w for w in clues if w in objects][:2],
                               events=[w for w in clues if w in events - objects][:2])
                    # Recombining a fragment of 'billing plan' with part of
                    # 'proration' is insufficient without a whole anchor.
                    if not (why['objects'] and why['events']):
                        continue
                    if not same and not any(contains(query.text, w) for w in
                                            card['events'] | card['aliases'][1]) and not set(why['events']) - _WEAK_PARTS:
                        continue
        elif why and not support_score and 'kind' not in card and len(why['terms']) < 2:
            if not why['terms'] and (len(clues) < 3 or not why['stacks']):
                continue
            if len(clues) < 2 and not any(' ' in term or not term.isascii() and len(term) >= 4
                                           or freq[term] <= 3 and term not in _WEAK_PARTS and why['stacks']
                                           for term in why['terms']):
                continue
        if why:
            if supporting:
                score += support_score
                why['concepts'] = list(dict.fromkeys([*supporting, *why.get('concepts', [])]))[:4]
            if 'kind' not in card:
                identifiers = [t for t in why['terms'] if len(t) >= 3 and
                               (not t.isascii() or t.isdigit() or freq[t] <= 3)]
                if identifiers and (why['stacks'] or len(identifiers) >= 2) and (not strong or len(identifiers) >= 2):
                    score += 12 + 4 * min(2, len(identifiers))
                # Preserve a specific API/feature lookup even when related
                # examples have more English aliases in their object lists.
                if not strong and why['stacks'] and any(len(t) >= 3 and not t.isascii() for t in why['terms']):
                    score += 9
            result.append((score, card, why))
    # When an adaptation and its source compete for the one slot per repo,
    # prefer the original only if the actual problem corroborates it better.
    scores = {card['id']: score for score, card, _ in result}
    for idx, (score, card, why) in enumerate(result):
        source = card.get('inspiredBy')
        if source in scores and source in semantic:
            strength, _, strong = semantic[source]
            # Do not override a concrete object/action pair with a bare noun
            # from its inspiration (e.g. a lease vs a failed renewal).
            source_is_specific = direct.get(source, 0) >= 25 or strength >= semantic.get(card['id'], (0,))[0] + 10
            if (strong and strength > semantic.get(card['id'], (0,))[0]
                    and (source_is_specific or not (why.get('events') and why.get('objects')))):
                result[idx] = min(score, scores[source]), card, why
    return result


def suggest(cards, profile, *, task='', topic='', stacks=(), findings=(), method='hybrid'):
    vocab = vocabulary()
    query = _intent(profile, task, topic, stacks, findings, vocab)
    examples = list(comparisons(cards))
    if not query.explicit and not query.topic and _non_engineering(query.text):
        return [], []
    if task and not topic and not findings and method == 'hybrid':
        query = replace(query, text=expanded(query.text))
    ranked = []
    for card in cards:
        match = _rank(card, query)
        if match:
            score, why = match
            ranked.append((score, card, why))
    direct = {card['id']: score for score, card, _ in ranked}
    for card in examples:
        match = rank(card, query)
        if match:
            score, why = match
            # Keep the original if both clues identify its exact subject. A
            # downstream scenario isn't the upstream project's paired test.
            existing = direct.get(card['inspiredBy'], 0)
            if existing >= 25 and existing * 3 >= score * 2:
                continue
            ranked.append((score, card, why))
    if method == 'lexical' or topic or query.explicit:
        return _shortlist(ranked, query, vocab)
    # Controlled intent pairs are explainable, local and do not expose user text.
    original = query.text.partition(' | ')[0]
    focus = {tag: bool(re.search(event, original)) for tag, obj, event in _MECHANISMS
             if re.search(obj, original) and re.search(event, query.text)}
    if method == 'concept':
        ranked = []
    elif task:
        ranked = _corroborate([*cards, *examples], query, ranked, direct)
    if focus:
        scores = {card['id']: (score, why) for score, card, why in ranked}
        for card in [*cards, *examples]:
            tag = card['id'] if card['id'] in focus else card['topic']
            if tag not in focus or ('kind' in card and _overlap(card, query) is None):
                continue
            score, existing = scores.get(card['id'], (0, {}))
            why = dict(terms=[], concepts=[card['topic']], stacks=sorted(query.stacks.intersection(card['stacks'])))
            if 'kind' in card:
                why.update(objects=[], events=[])
            why.update(existing, mechanism=card['topic'])
            # A normalized action is weaker than a literal pair. Let the
            # ordinary card evidence break ties between plausible mechanisms.
            ranked.append((score + (50 if focus[tag] else 38), card, why))
    return _shortlist(ranked, query, vocab)


def _shortlist(ranked, query, vocab):
    ranked.sort(key=lambda row: (-row[0], 'kind' in row[1], row[1]['id']))
    selected = []
    seen = set()
    for score, card, why in ranked:
        # A high-scoring analogy can collect many synonyms for one symptom;
        # its lead alone must not erase corroborated independent alternatives.
        if card['repo'] in seen or (score * 2 < ranked[0][0] and not (score >= 45 and len(why.get('concepts', ())) >= 3)):
            continue
        if selected and 'kind' in card and not (why['objects'] and why['events']) and not why.get('concepts'):
            continue
        item = {k: v for k, v in card.items() if k not in ('terms', 'objects', 'events', 'aliases') and v != ''}
        item['why'] = why
        context = query.scope or query.stacks
        origins = card.get('originStacks', card['stacks'])
        item['crossStack'] = bool(context and origins and not context.intersection(origins))
        seen.add(card['repo'])
        selected.append(item)
        if len(selected) == 3:
            break
    guides = dict.fromkeys('references/' + guide + '.md' for key, guide in vocab['guides'].items()
                           if key in query.concepts or key in query.explicit)
    return selected, list(guides)[:3]
