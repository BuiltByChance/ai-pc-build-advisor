"""显式本地演示模式。规则理解需求，但 RAG 和业务工具仍真实运行。"""
import json
import re

from services import database, hardware_service
from services.requirements import RESOLUTIONS, WORKLOADS, infer_patch
from tools.hardware_tools import make_tools


def part_mentions(question):
    text = hardware_service.normalize(question)
    matches = []
    for p in database.catalog():
        name = hardware_service.normalize(p['name'])
        if name in text or re.search(r'(?<![a-zA-Z0-9])' + p['id'] + r'(?![a-zA-Z0-9])', question, re.I):
            matches.append((len(name), p))
            continue
        alias = None
        if p['category'] == 'gpu':
            alias = re.search(r'(?:RTX|RX)\s*\d{4}\s*(?:SUPER|XT|Ti)?', p['name'], re.I)
        elif p['category'] == 'cpu':
            alias = re.search(r'\d{4,5}(?:X3D|KF|F|X)?', p['name'], re.I)
        if alias and hardware_service.normalize(alias.group()) in text:
            matches.append((len(hardware_service.normalize(alias.group())), p))
    # 型号最长匹配优先，避免 4060 Ti 被识别为 4060。
    by_category = {}
    for _, p in sorted(matches, key=lambda m: m[0]):
        by_category[p['category']] = p
    for prefix in ('A520', 'B550', 'B650', 'H610', 'B760', 'Z790'):
        if prefix.lower() in text and 'motherboard' not in by_category:
            by_category['motherboard'] = next(p for p in database.catalog() if p['category'] == 'motherboard' and p['name'].startswith(prefix))
    return list(by_category.values())


def extract_budget(question):
    match = re.search(r'(\d+(?:\.\d+)?)\s*([千万kK])?\s*(?:元|块|左右|预算)', question)
    if not match:
        match = re.search(r'预算\D{0,8}(\d+(?:\.\d+)?)\s*([千万kK])?', question)
    if not match:
        return None
    number = float(match.group(1)) * {'千': 1000, '万': 10000, 'k': 1000, 'K': 1000}.get(match.group(2), 1)
    return int(number) if number > 0 else None


def component_query(question):
    whole_pc = ('装机', '整机', '整套', '三套', '一套', '配置', '已有', '已经有', '忘了说', '预算提高', '预算改', '重新')
    if any(word in question for word in whole_pc):
        return None
    types = {'显卡': 'gpu', '主板': 'motherboard', '内存': 'ram', '固态': 'ssd', '硬盘': 'ssd',
             '电源': 'psu', '机箱': 'case', '散热器': 'cooler', '处理器': 'cpu', 'CPU': 'cpu'}
    if any(word in question for word in ('推荐', '多少钱', '价格', '查询', '买', '有哪些')):
        return next((category for word, category in types.items() if word in question), None)
    return None


def format_plan_summary(result, profile, sources=None):
    if not result.get('plans'):
        return result.get('message', result.get('error', '暂时无法生成配置'))
    lines = '\n'.join(f"- **{p['title']}**：¥{p['total']:,}，剩余 ¥{p['remaining']:,}，{p['compatibility']}。{p['reason']}。" for p in result['plans'])
    owned = [p['name'] for p in database.catalog() if p['id'] in profile['owned_ids']]
    demand = profile['demand']
    warning = next((w for p in result['plans'] for w in p.get('warnings', [])), None)
    references = '\n\n**知识库依据**：' + '；'.join(f"{d['source']} / {d['section']} [{d['citation']}]" for d in (sources or [])[:3]) if sources else ''
    return (f"已按 **¥{profile['budget']:,} 新购预算**和 **{RESOLUTIONS[demand['resolution']]} · {WORKLOADS[demand['workload']]}** 生成 {len(result['plans'])} 套参考配置。"
            + (f"已有配件：{'、'.join(owned)}，新购支出记为零。" if owned else '')
            + f"\n\n{lines}" + (f'\n\n**需求提醒**：{warning}' if warning else '') + references
            + '\n\n详细配置及相对指标已保存，可对比三套方案并下载 Excel。价格为课程参考价。')


def demo_reply(session_id, question, trace, on_event=None, origin='本地规则调用', rag_mode='local'):
    tools = {t.name: t for t in make_tools(session_id, trace, on_event=on_event, origin=origin, rag_mode=rag_mode)}

    def call(name, **args):
        return json.loads(tools[name].invoke(args))

    profile = call('get_user_profile')
    mentioned = part_mentions(question)
    ids = [p['id'] for p in mentioned]
    if any(x in question for x in ('兼容', '能不能搭', '能搭配', '能装在', '能一起', '能用吗', '检查')) and ids and not any(x in question for x in ('已有', '已经有')):
        for p in mentioned:
            call('query_hardware', query=p['id'])
        knowledge = call('search_hardware_knowledge', question=question)
        report = call('check_compatibility', ids=ids)
        details = '\n'.join(f"- **{r['rule']} · {r['status']}**：{r['detail']}" for r in report['checks'])
        return f"### 检测结果：{report['status']}\n{details or '目前仅识别到一个配件。'}\n\n待补齐：{'、'.join(report['missing']) or '无'}。\n\n{report['note']}"
    if '导出' in question or '下载' in question:
        strategy = 'all' if any(word in question for word in ('全部', '所有', '三套')) else 'balanced' if '均衡' in question else 'value' if '性价比' in question else 'gaming'
        result = call('export_build', strategy=strategy, file_format='csv' if 'csv' in question.lower() else 'xlsx')
        return result.get('message', result.get('error', '导出完成'))
    if any(word in question for word in ('对比方案', '对比配置', '前后对比', '对比上一次', '对比三套')):
        result = call('compare_builds')
        if 'error' in result:
            return result['error']
        return '\n'.join(f"- **{p['title']}**：本次 ¥{p['cost']:,}，" +
                         (f"上次 ¥{p['previous_cost']:,}，变动 ¥{p['cost_change']:+,}。" if p['previous_cost'] is not None else '暂无上次方案。')
                         for p in result['comparison'])
    budget = extract_budget(question)
    component = component_query(question)
    if component and not ids:
        rows = call('query_hardware', category=component, max_price=budget)
        if isinstance(rows, list) and rows:
            return '目录中符合条件的配件（课程参考价）：\n\n' + '\n'.join(
                f"- {p['name']}：¥{p['price']:,}，{p['notes']}。" for p in rows[:12])
        return '目录中暂时没有符合价格条件的配件，可以提高该配件的预算或补充型号。'
    if component and ids:
        rows = [r for p in mentioned for r in call('query_hardware', query=p['id'])]
        return '\n'.join(f"- {p['name']}：¥{p['price']:,}（课程参考价），{p['notes']}。" for p in rows)
    own_request = any(x in question for x in ('已有', '已经有', '自带', '我有一张', '我有一个', '不用买', '忘了说'))
    if own_request and not mentioned:
        return '请告诉我已有配件的完整型号，例如 RTX 4060 或 Ryzen 5 7500F。我会将其采购成本记为 0，并重新计算剩余预算。'
    remove_request = any(x in question for x in ('卖掉', '不再使用', '移除', '去掉已有'))
    demand_change = infer_patch(question)
    explanatory = any(question.startswith(word) for word in ('为什么', '什么是', '解释', '原理', '怎么判断'))
    usage = question[:160] if demand_change and not explanatory and (budget or any(x in question for x in ('装机', '主要', '需求', '调整', '想玩', '改为', '改成', '升级'))) else None
    if budget or own_request or remove_request or usage:
        for p in mentioned if own_request or remove_request else []:
            call('query_hardware', query=p['id'])
        profile = call('update_profile', budget=budget, usage=usage, **(demand_change if usage else {}),
                       owned_ids=ids if own_request and not remove_request else [],
                       remove_owned_ids=ids if remove_request else [])
        if 'error' in profile:
            return profile['error']
    build_request = not explanatory and bool(budget or own_request or remove_request or usage or any(x in question for x in ('装机', '配置', '推荐一套', '推荐三套', '升级', '重新', '方案')))
    if build_request:
        if not profile['budget']:
            return '请先告诉我本次新购预算（人民币元），以及主要用途，我就可以生成配置。'
        sources = call('search_hardware_knowledge', question=f"{question} {profile['usage']} {profile['demand']['resolution']} {WORKLOADS[profile['demand']['workload']]} 预算兼容性")
        result = call('recommend_builds')
        if not result.get('plans'):
            return result.get('message', result.get('error', '暂时无法生成配置'))
        first = result['plans'][0]
        call('calculate_price', ids=first['ids'])
        call('check_compatibility', ids=first['ids'])
        return format_plan_summary(result, profile, sources if isinstance(sources, list) else None)
    if ids:
        rows = []
        for p in mentioned:
            result = call('query_hardware', query=p['id'])
            if result and isinstance(result, list):
                rows.append(f"- {p['name']}：¥{p['price']:,}（参考价），{p['notes']}。")
        if rows:
            return '\n'.join(rows)
    result = call('search_hardware_knowledge', question=question)
    if not isinstance(result, list):
        return '知识库检索暂不可用，请检查本地索引。'
    return '在硬件知识库中检索到以下参考内容：\n\n' + '\n\n'.join(
        f"**来源：{d['source']} / {d['section']} [{d['citation']}]**\n\n{d['content']}" for d in result[:2])
