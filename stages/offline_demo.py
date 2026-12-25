"""显式本地演示模式。规则理解需求，但 RAG 和业务工具仍真实运行。"""
import json
import re

from services import database, hardware_service
from services.requirements import RESOLUTIONS, WORKLOADS, infer_patch
from services.constraints import infer_constraints
from services.hardware_compare import mentioned_parts, comparison_request
from tools.hardware_tools import make_tools


def part_mentions(question):
    return list({p['category']: p for p in mentioned_parts(question)}.values())


def extract_budget(question):
    match = re.search(r'(?<!预留)(?<!保留)(?<!留出)预算\s*(?:为|是|提高到|提升到|调整为|调整到|改为|改成|增加到|降到|控制在|上限|不超过|大约|约|只有)?\s*(\d+(?:\.\d+)?)\s*([千万kK])?', question)
    if not match:
        match = next((m for m in re.finditer(r'(\d+(?:\.\d+)?)\s*([千万kK])?\s*(?:元|块)?\s*预算', question) if not any(word in question[max(0, m.start()-8):m.start()] for word in ('预留','留出','保留预算'))), None)
    if not match:
        match = next((m for m in re.finditer(r'(\d+(?:\.\d+)?)\s*([千万kK])?\s*(?:元|块|左右)', question)
                      if not any(word in question[max(0, m.start()-8):m.start()] for word in ('预留', '留出', '保留预算'))), None)
    if not match:
        return None
    number = float(match.group(1)) * {'千': 1000, '万': 10000, 'k': 1000, 'K': 1000}.get(match.group(2), 1)
    return int(number) if number > 0 else None


def component_query(question):
    whole_pc = ('装机', '整机', '整套', '三套', '一套', '配置', '已有', '已经有', '忘了说', '预算提高', '预算改', '重新', '升级', '旧电脑', '旧机', '预留', '约束')
    if any(word in question for word in whole_pc):
        return None
    types = {'显卡': 'gpu', '主板': 'motherboard', '内存': 'ram', '固态': 'ssd', '硬盘': 'ssd',
             '电源': 'psu', '机箱': 'case', '散热器': 'cooler', '处理器': 'cpu', 'CPU': 'cpu'}
    if any(word in question for word in ('推荐', '多少钱', '价格', '查询', '买', '有哪些')):
        return next((category for word, category in types.items() if word in question), None)
    return None


def upgrade_request(question, profile, mentioned):
    """明确旧机升级的允许替换范围；没有指定时默认性能配件可换，其他锁定。"""
    if any(word in question for word in ('全新装机', '恢复新装', '退出升级模式')):
        return {'enabled': False, 'owned_ids': [], 'replaceable_ids': []}
    explicit = any(word in question for word in ('旧电脑', '旧机', '旧配置', '原电脑', '只换', '允许更换', '允许替换')) or ('升级' in question and any(word in question for word in ('预算','推荐','想','准备','帮我','换','模式','设置')))
    if not explicit or any(question.startswith(word) for word in ('为什么', '解释', '什么是')) or any(word in question for word in ('导出','下载','打印','对比','比较','检查')):
        return None
    existing = {p['category']: p for p in database.catalog(include_archived=True) if p['id'] in profile.get('owned_ids', [])}
    inventory = any(word in question for word in ('旧电脑', '旧机', '原电脑', '旧配置', '我有', '已有', '已经有'))
    if inventory:
        existing.update({p['category']: p for p in mentioned})
    if not existing:
        return None
    types = {'cpu': ('cpu','处理器'), 'gpu': ('gpu','显卡'), 'ram': ('内存',), 'ssd': ('ssd','固态','硬盘'),
             'motherboard': ('主板',), 'psu': ('电源',), 'case': ('机箱',), 'cooler': ('散热',)}
    match = re.search(r'(?:只(?:允许)?(?:换|升级|更换)|(?:允许|可以|可)(?:更换|替换|升级))([^。；\n]{0,60})', question.lower())
    if match:
        portion = re.split(r'保留|预算|不换|其他', match[1])[0]
        categories = {category for category, names in types.items() if any(name in portion for name in names)}
        replaceable = [p['id'] for category, p in existing.items() if category in categories]
    elif profile.get('upgrade_mode') and profile.get('replaceable_ids'):
        replaceable = [i for i in profile['replaceable_ids'] if i in {p['id'] for p in existing.values()}]
    else:
        replaceable = [p['id'] for c,p in existing.items() if c in ('cpu','gpu','ram','ssd')]
    return {'enabled': True, 'owned_ids': [p['id'] for p in mentioned] if inventory else [], 'replaceable_ids': replaceable}


def format_hardware_comparison(result):
    if 'error' in result:
        return result['error']
    lines = ['| 型号 | 参考价 | 游戏相对指数 | 创作相对指数 | 演示功耗 | 已知配件兼容性 |', '|---|---:|---:|---:|---:|---|']
    for p in result['parts']:
        status = p['compatibility']['status'] if p['compatibility'] else '待补充已有配件'
        lines.append(f"| {p['name']} | ¥{p['reference_price']:,} | {p['game_index'] if p['game_index'] is not None else '—'} | {p['creator_index'] if p['creator_index'] is not None else '—'} | {str(p['power'])+' W' if p['power'] else '—'} | {status} |")
    return f"### {result['category']} 单品对比\n\n" + '\n'.join(lines) + '\n\n' + result['price_note']


def format_plan_summary(result, profile, sources=None):
    if not result.get('plans'):
        return result.get('message', result.get('error', '暂时无法生成配置'))
    lines = '\n'.join(f"- **{p['title']}**：¥{p['total']:,}，剩余 ¥{p['remaining']:,}，{p['compatibility']}。{p['reason']}。" for p in result['plans'])
    owned = [p['name'] for p in database.catalog(include_archived=True) if p['id'] in profile['owned_ids']]
    demand = profile['demand']
    warning = next((w for p in result['plans'] for w in p.get('warnings', [])), None)
    references = '\n\n**知识库依据**：' + '；'.join(f"{d['source']} / {d['section']} [{d['citation']}]" for d in (sources or [])[:3]) if sources else ''
    if result.get('upgrade_mode'):
        for plan in result['plans']:
            changed = [r['new_name'] for r in plan.get('changes', []) if r['status'] == '更换']
            gains = plan.get('gains', {})
            lines += f"\n- {plan['title']}更换：{'、'.join(changed)}；游戏指数变化 {gains.get('gaming',0):+.1f}，创作指数变化 {gains.get('creator',0):+.1f}。"
    constraints_text = '\n\n**强制约束与偏好**：' + '；'.join(result.get('constraint_labels', [])) if result.get('constraint_labels') else ''
    ranking_text = ''
    if ranking := result.get('rerank'):
        if ranking['status'] == 'applied':
            ranking_text = f"\n\n**LLM 候选重排序**：从 {ranking['candidate_count']} 个已验证候选中选择，调整了 {ranking['changed_count']} 套算法默认方案。"
        elif ranking['status'] == 'fallback':
            ranking_text = '\n\n**LLM 候选重排序**：本轮排名未通过校验或模型暂不可用，已使用算法默认方案。'
        else:
            ranking_text = '\n\n**LLM 候选重排序**：本轮可选候选不足，使用算法方案。'
    return (f"已按 **¥{profile['budget']:,} 新购预算**和 **{RESOLUTIONS[demand['resolution']]} · {WORKLOADS[demand['workload']]}** 生成 {len(result['plans'])} 套参考{'升级' if result.get('upgrade_mode') else '配置'}方案。"
            + (f"已有配件：{'、'.join(owned)}，保留配件新购支出记为零。" if owned else '')
            + constraints_text
            + f"\n\n{lines}" + ranking_text + (f'\n\n**需求提醒**：{warning}' if warning else '') + references
            + '\n\n详细配置及相对指标已保存，可对比方案并下载 Excel 或 PDF。价格为课程参考价。')


def demo_reply(session_id, question, trace, on_event=None, origin='本地规则调用', rag_mode='local', recommendation_reranker=None):
    from services.clarification import is_knowledge_question, ownership_patch, CLEAR_OWNED
    tools = {t.name: t for t in make_tools(session_id, trace, on_event=on_event, origin=origin, rag_mode=rag_mode,
                                          recommendation_reranker=recommendation_reranker)}

    def call(name, **args):
        return json.loads(tools[name].invoke(args))

    profile = call('get_user_profile')
    mentioned = part_mentions(question)
    ids = [p['id'] for p in mentioned]
    comparable = comparison_request(question)
    if comparable:
        call('search_hardware_knowledge', question=question)
        return format_hardware_comparison(call('compare_hardware', ids=comparable))
    if any(x in question for x in ('兼容', '能不能搭', '能搭配', '能装在', '能一起', '能用吗', '检查')) and ids and not any(x in question for x in ('已有', '已经有')):
        for p in mentioned:
            call('query_hardware', query=p['id'])
        knowledge = call('search_hardware_knowledge', question=question)
        report = call('check_compatibility', ids=ids)
        details = '\n'.join(f"- **{r['rule']} · {r['status']}**：{r['detail']}" for r in report['checks'])
        return f"### 检测结果：{report['status']}\n{details or '目前仅识别到一个配件。'}\n\n待补齐：{'、'.join(report['missing']) or '无'}。\n\n{report['note']}"
    if any(word in question for word in ('导出', '下载', '打印')):
        strategy = 'all' if any(word in question for word in ('全部', '所有', '三套')) else 'balanced' if any(x in question for x in ('均衡', '长期升级')) else 'value' if any(x in question for x in ('性价比', '最小成本')) else 'gaming'
        file_format = 'pdf' if 'pdf' in question.lower() or '打印' in question else 'csv' if 'csv' in question.lower() else 'xlsx'
        result = call('export_build', strategy=strategy, file_format=file_format)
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
    inventory = ownership_patch(question, profile)
    own_request = bool(inventory['owned_ids']) or any(x in question for x in ('已有', '已经有', '自带', '我有一张', '我有一个', '不用买', '忘了说'))
    remove_request = bool(inventory['remove_owned_ids']) or any(x in question for x in CLEAR_OWNED)
    if own_request and not mentioned and not remove_request:
        return '请告诉我已有配件的完整型号，例如 RTX 4060 或 Ryzen 5 7500F。我会将其采购成本记为 0，并重新计算剩余预算。'
    demand_change = infer_patch(question)
    explanatory = is_knowledge_question(question)
    rules = infer_constraints(question) if not explanatory else {}
    upgrade = upgrade_request(question, profile, mentioned) if not explanatory else None
    if rules:
        updated = call('set_build_constraints', constraints=rules)
        if 'error' in updated:
            return updated['error']
        profile = updated
    if upgrade:
        updated = call('configure_upgrade', **upgrade)
        if 'error' in updated:
            return updated['error']
        profile = updated
    usage = question[:160] if demand_change and not explanatory and (budget or any(x in question for x in ('装机', '主要', '需求', '调整', '想玩', '改为', '改成', '升级'))) else None
    if not explanatory and (budget or own_request or remove_request or usage):
        for p in mentioned if own_request or remove_request else []:
            call('query_hardware', query=p['id'])
        profile = call('update_profile', budget=budget, usage=usage, **(demand_change if usage else {}), **inventory)
        if 'error' in profile:
            return profile['error']
    build_request = not explanatory and bool(budget or own_request or remove_request or usage or rules or upgrade or any(x in question for x in ('装机', '配置', '推荐一套', '推荐三套', '升级', '重新', '方案')))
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
