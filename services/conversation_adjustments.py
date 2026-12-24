"""Recognize explicit follow-up budget and single-category price adjustments."""
import re
from decimal import Decimal

CATEGORY_ALIASES = {
    'cpu': r'CPU|处理器', 'motherboard': r'主板', 'gpu': r'GPU|显卡',
    'ram': r'内存', 'ssd': r'SSD|固态(?:硬盘)?|硬盘', 'psu': r'电源',
    'case': r'机箱', 'cooler': r'散热(?:器)?',
}
MORE = r'增加|提高|提升|追加|加上|多花|多加|多给|上调|加|多'
LESS = r'减少|降低|下调|减去|减掉|少花|省下|节省|少加|少给|省|减|少'
AMOUNT = r'(?:\d+(?:[,，]\d{3})*(?:\.\d+)?\s*[万千百kK]?|[零一二两三四五六七八九十百千万]+)'
RELATIVE = re.compile(
    rf'(?P<prefix>(?:(?:总|整机|新购)?预算\s*(?:再|还|额外)?\s*|在(?:原|现有|当前)预算基础上\s*|(?:再|额外|再多|再少|还想|我想|那就|能不能|可以)?\s*))'
    rf'(?P<verb>{MORE}|{LESS}|[+＋\-－])\s*(?:预算\s*)?(?!到|至|为|成)(?P<amount>{AMOUNT})\s*(?:元|块|人民币)?',
    re.I,
)
HIGHER = re.compile(r'(?:更|稍微|略微|再)贵|贵(?:一?点|一?些|些|的)|高价(?:位)?|价格(?:更|再)?高|价位(?:更|再)?高|更高价|提价')
LOWER = re.compile(r'(?:更|稍微|略微|再)便宜|便宜(?:一?点|一?些|些|的)|低价(?:位)?|价格(?:更|再)?低|价位(?:更|再)?低|更低价|降价')
DIGITS = dict(zip('零一二三四五六七八九', range(10))) | {'两': 2}


def amount_yuan(text):
    value = text.replace(',', '').replace('，', '').strip()
    numeric = re.fullmatch(r'(\d+(?:\.\d+)?)\s*([万千百kK]?)', value)
    if numeric:
        return int(Decimal(numeric[1]) * {'':1, '百':100, '千':1000, '万':10000, 'k':1000, 'K':1000}[numeric[2]])
    if value and all(ch in DIGITS for ch in value):
        return int(''.join(str(DIGITS[ch]) for ch in value))
    total = section = digit = 0
    last_unit = 1
    for ch in value:
        if ch in DIGITS:
            digit = DIGITS[ch]
            if ch == '零':
                last_unit = 1
        elif ch == '万':
            total += (section + digit or 1) * 10000
            section = digit = 0
            last_unit = 10000
        else:
            unit = {'十':10, '百':100, '千':1000}[ch]
            section += (digit or 1) * unit
            digit = 0
            last_unit = unit
    return total + section + digit * (max(1, last_unit // 10))


def categories_in(text):
    return [key for key, pattern in CATEGORY_ALIASES.items() if re.search(pattern, text, re.I)]


def component_intent(question):
    """Resolve the requested component from the clause that describes its price."""
    if re.search(r'多少钱|贵不贵|便宜吗|哪个更贵|哪个更便宜|是否更贵',question) or (re.search(r'吗[？?。]*$',question) and not re.search(r'换|调整|改|挑|选|推荐',question)):
        return None
    clauses = re.split(r'[，,。；;！？!？\n]', question)
    candidates = []
    for clause in clauses:
        categories = categories_in(clause)
        higher, lower = HIGHER.search(clause), LOWER.search(clause)
        if categories and not (higher or lower) and re.search(r'换(?:个|一款|一张|一颗)?\s*(?:更)?便宜|选择便宜|挑便宜',clause):
            lower = True
        if categories and not (higher or lower) and not re.search(r'总预算|整机预算|新购预算',clause):
            if re.search(r'(?:预算|价位|价格)\s*(?:再)?(?:增加|减少|加|减|提高|降低)\s*'+AMOUNT,clause):
                return {'error':'请明确总预算是否需要调整，并使用“把显卡换贵一点”或“把显卡换便宜一点”来指定配件价格方向。'}
        if categories and (higher or lower):
            if higher and lower or len(categories) != 1:
                return {'error': '请明确这次要调整的一类配件，以及希望价格更高还是更低。'}
            candidates.append((categories[0], 'higher' if higher else 'lower'))
    if not candidates:
        categories = categories_in(question)
        higher, lower = HIGHER.search(question), LOWER.search(question)
        if len(categories) == 1 and bool(higher) != bool(lower) and re.search(r'换|调整|挑|选择|选|改|改成',question) and not re.search(r'已有|已经有|自带|整机|整套|整套配置',question):
            candidates.append((categories[0], 'higher' if higher else 'lower'))
    if not candidates:
        return None
    if len(set(candidates)) != 1:
        return {'error': '请一次明确要调整的一类配件，以便保留其余配件并检查兼容性。'}
    category, direction = candidates[0]
    strategy = ('value' if any(word in question for word in ('性价比','最小成本')) else
                'balanced' if any(word in question for word in ('均衡','长期升级')) else
                'gaming' if any(word in question for word in ('游戏优先','游戏性能优先','性能提升优先')) else None)
    strict = bool(re.search(r'(?:其他|其它|其余|剩余)(?:的)?(?:[一二三四五六七八\d]+件)?(?:配件|硬件|组件)?\s*(?:保持不变|都不变|不变|不换|保持原样|不要动|不要变|不动)|只(?:允许)?(?:换|更换|调整)|仅(?:换|更换|调整)|只改', question))
    return {'category': category, 'direction': direction, 'strategy': strategy, 'keep_others': strict}


def relative_budget(question, current_budget):
    """Resolve a signed change once, retaining non-budget requirements in the text."""
    if re.search(r'(?:预算|再|额外)\s*(?:再)?(?:增加|减少|提高|降低|加|减|省)\s*(?:一点|一些|点|些|一丢丢)', question):
        return {'error':'请告诉我希望增加或减少多少元。当前预算保持不变。'}
    matches = []
    for match in RELATIVE.finditer(question):
        prefix = match['prefix']
        clause_start = max(question.rfind(mark, 0, match.start()) for mark in ('，', ',', '。', '；', ';', '\n')) + 1
        before = question[clause_start:match.start()]
        explicit = '预算' in match.group()
        # A component's own price or reserve is not a change to the whole-PC budget.
        if any(word in before for word in ('预留','留出','保留预算')) or categories_in(before) and not any(word in prefix for word in ('总预算','整机预算','新购预算')):
            continue
        if not explicit and categories_in(re.split(r'[，,。；;！？!？\n]',question[clause_start:])[0]):
            continue
        if not explicit and before.strip() and not re.fullmatch(r'[我想要请帮那就可以能不能再还先大概给一点\s]*', before):
            continue
        matches.append(match)
    if not matches:
        # Do not let an unquantified relative budget instruction become a guessed amount.
        if re.search(r'预算\s*(?:再)?(?:增加|减少|提高|降低|加|减)\s*(?:一?点|一?些|吧)\b',question):
            return {'error':'请告诉我希望增加或减少多少元。当前预算保持不变。'}
        return None
    if len(matches) != 1:
        return {'error':'请明确一次调整的金额，或直接给出调整后的总预算。'}
    if current_budget is None:
        return {'error':'当前会话还没有保存总预算，请先提供调整后的总预算。','missing_budget':True}
    match = matches[0]
    tail=question[match.end():].lstrip()
    if tail.startswith(('%','％','分之','点','些')):
        return {'error':'请用人民币金额说明希望增加或减少多少元，或直接给出新的总预算。'}
    amount = amount_yuan(match['amount'])
    if amount <= 0:
        return {'error':'请提供大于零的预算调整金额。'}
    delta = -amount if re.fullmatch(rf'{LESS}|[-－]', match['verb']) else amount
    new_budget = current_budget + delta
    if not 1 <= new_budget <= 1000000:
        return {'error':f'目前预算为 ¥{current_budget:,}，该调整会超出 1 至 1,000,000 元的有效范围。请重新指定金额。'}
    return {'previous':current_budget, 'budget':new_budget, 'delta':delta,
            'question':question[:match.start()] + f'预算调整到{new_budget}元' + question[match.end():]}


def explicit_total_budget(question):
    """For a component request, accept only an explicit new overall budget."""
    from stages.offline_demo import extract_budget
    question=re.sub(r'(?<=\d)[,，](?=\d{3}(?:\D|$))','',question)
    for clause in re.split(r'[，,。；;！？!？\n]',question):
        budget_match=re.search(r'预算',clause)
        if re.search(r'(?:总|整机|新购)预算',clause) or budget_match and not categories_in(clause[:budget_match.start()]):
            value = extract_budget(clause)
            if value is not None:
                return value
        if re.search(r'\d+\s*(?:元|块)?\s*(?:总|整机|新购)?预算', clause) and not categories_in(clause):
            value = extract_budget(clause)
            if value is not None:
                return value
    return None
