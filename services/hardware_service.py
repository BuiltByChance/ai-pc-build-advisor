"""纯业务逻辑：硬件查询、价格计算和可解释兼容性检查。"""
import csv
import io
import math
import re
from itertools import product

from config.constants import CATEGORIES, STRATEGIES
from config.settings import PRICE_LABEL
from services.database import catalog


def normalize(text):
    return re.sub(r'[^a-z0-9\u4e00-\u9fff]', '', text.lower())


def search_hardware(query='', category='', max_price=None):
    needle = normalize(query)
    rows = []
    for part in catalog():
        if category and category != part['category']:
            continue
        if max_price is not None and part['price'] > max_price:
            continue
        if needle and needle not in normalize(part['name']) and needle != normalize(part['id']):
            continue
        rows.append(part)
    return rows


def resolve_parts(ids):
    lookup = {p['id']: p for p in catalog()}
    unknown = [i for i in ids if i not in lookup]
    if unknown:
        raise ValueError('目录中没有这些 ID：' + ', '.join(unknown))
    parts = [lookup[i] for i in ids]
    categories = [p['category'] for p in parts]
    if len(categories) != len(set(categories)):
        raise ValueError('每类硬件仅支持一个演示配件或套装，请确认是否有重复选择。')
    return parts


def calculate_price(ids, owned_ids=None, budget=None):
    parts = resolve_parts(ids)
    owned = set(owned_ids or [])
    lines = [{'id': p['id'], 'category': CATEGORIES[p['category']], 'name': p['name'],
              'reference_price': p['price'], 'cost': 0 if p['id'] in owned else p['price'],
              'owned': p['id'] in owned} for p in parts]
    total = sum(p['cost'] for p in lines)
    return {'items': lines, 'total': total, 'reference_total': sum(p['reference_price'] for p in lines),
            'budget': budget, 'remaining': None if budget is None else budget - total,
            'within_budget': None if budget is None else total <= budget, 'price_note': PRICE_LABEL}


def power_requirement(cpu, gpu):
    return math.ceil((cpu['watts'] + gpu['watts'] + 60) * 1.25)


def check_parts(parts):
    by = {p['category']: p for p in parts}
    cpu, mb, gpu, ram, ssd, psu, case, cooler = (by.get(x) for x in CATEGORIES)
    checks = []

    def rule(name, passed, detail):
        checks.append({'rule': name, 'status': '通过' if passed else '不通过', 'detail': detail})

    if cpu and mb:
        rule('CPU / 主板插槽', cpu['socket'] == mb['socket'], f"{cpu['socket']} / {mb['socket']}")
    if mb and ram:
        rule('主板 / 内存类型', mb['memory'] == ram['memory'], f"{mb['memory']} / {ram['memory']}")
    if mb and case:
        rule('主板 / 机箱板型', mb['form'] in case['form'].split('|'), f"{mb['form']} / 支持 {case['form']}")
    if gpu and case:
        rule('显卡 / 机箱长度', gpu['length'] <= case['length'], f"显卡 {gpu['length']} mm，限长 {case['length']} mm")
    if cooler and case:
        rule('散热器 / 机箱限高', cooler['height'] <= case['height'], f"散热器 {cooler['height']} mm，限高 {case['height']} mm")
    if cooler and cpu:
        rule('散热器 / CPU 插槽', cpu['socket'] in cooler['socket'].split('|'), f"CPU {cpu['socket']}，支持 {cooler['socket']}")
        rule('散热能力', cooler['watts'] >= cpu['watts'], f"CPU 估计 {cpu['watts']} W，散热能力 {cooler['watts']} W")
    if cpu and gpu and psu:
        required = power_requirement(cpu, gpu)
        rule('电源额定功率', psu['watts'] >= required, f"建议至少 {required} W，当前 {psu['watts']} W")
    if gpu and psu:
        rule('显卡供电接头', psu['connectors'] >= gpu['connectors'], f"需要 {gpu['connectors']}，提供 {psu['connectors']}（演示等效数）")
    if mb and ssd:
        rule('主板 M.2 插槽', mb['capacity'] >= 1, f"主板提供 {mb['capacity']} 个 M.2 插槽")
    missing = [CATEGORIES[c] for c in CATEGORIES if c not in by]
    failed = [c for c in checks if c['status'] == '不通过']
    return {'status': '不兼容' if failed else ('待补齐' if missing else '基础规则通过'),
            'checks': checks, 'missing': missing,
            'note': '演示规则基于目录参数；实物购买前需核对 BIOS、具体 SKU、厂商供电及安装尺寸。'}


def check_compatibility(ids):
    return check_parts(resolve_parts(ids))


def recommend_builds(budget, owned_ids=None, usage=''):
    if not isinstance(budget, int) or budget <= 0:
        raise ValueError('请提供大于零的整数预算。')
    owned_parts = resolve_parts(owned_ids or [])
    owned = {p['id'] for p in owned_parts}
    locked = {p['category']: p for p in owned_parts}
    focused_creator = any(word in usage for word in ('剪辑', '剪视频', '渲染', '创作', '视频'))
    high_resolution = any(word in usage.lower() for word in ('1440', '2k', '4k', '高画质', '光追'))
    competitive = any(word in usage.lower() for word in ('电竞', 'fps', '高刷', 'cs2', '瓦罗兰特'))
    groups = {c: [locked[c]] if c in locked else [] for c in CATEGORIES}
    for p in catalog():
        if p['category'] not in locked:
            groups[p['category']].append(p)

    def cost(p):
        return 0 if p['id'] in owned else p['price']

    def score(parts, total):
        cpu, mb, gpu, ram, ssd, psu, case, cooler = parts
        gpu_weight = .67 if high_resolution else .49 if competitive else .57
        balance_penalty = max(0, cpu['game'] - gpu['game'] - 14) * .32 + max(0, gpu['game'] - cpu['game'] - 25) * .12
        gaming = cpu['game'] * (1 - gpu_weight) + gpu['game'] * gpu_weight + min(ram['game'], 8) + min(ssd['game'], 5) - balance_penalty
        creator = cpu['creator'] * 0.47 + gpu['creator'] * 0.40 + ram['creator'] + ssd['creator']
        creator_weight = .57 if focused_creator else .40
        # 相对指数用于课程推荐。留出富余空间，避免为无收益部件浪费预算。
        return (gaming - total / 8000, gaming * (1 - creator_weight) + creator * creator_weight - total / 8000,
                (gaming * .62 + creator * .38) / max(total, 800) * 1000)

    candidates = []
    cheapest = None
    platforms = []
    for cpu, mb, ram, cooler in product(groups['cpu'], groups['motherboard'], groups['ram'], groups['cooler']):
        if cpu['socket'] == mb['socket'] and mb['memory'] == ram['memory'] and cpu['socket'] in cooler['socket'].split('|') and cooler['watts'] >= cpu['watts']:
            platforms.append((cpu, mb, ram, cooler))
    for cpu, mb, ram, cooler in platforms:
        for gpu, psu, case in product(groups['gpu'], groups['psu'], groups['case']):
            if (psu['watts'] < power_requirement(cpu, gpu) or psu['connectors'] < gpu['connectors']
                    or mb['form'] not in case['form'].split('|') or gpu['length'] > case['length']
                    or cooler['height'] > case['height'] or mb['capacity'] < 1):
                continue
            for ssd in groups['ssd']:
                parts = (cpu, mb, gpu, ram, ssd, psu, case, cooler)
                total = sum(cost(p) for p in parts)
                if cheapest is None or total < cheapest:
                    cheapest = total
                if total <= budget:
                    candidates.append((score(parts, total), total, parts))
    if not candidates:
        return {'budget': budget, 'usage': usage, 'owned_ids': list(owned), 'plans': [], 'minimum_budget': cheapest,
                'message': ('已有配件之间或与目录其他配件无法形成完整兼容配置' if cheapest is None
                            else f'当前最低可行的新购预算为 {cheapest} 元。')}
    chosen = set()
    plans = []
    for index, (strategy, title) in enumerate(STRATEGIES.items()):
        ranked = sorted(candidates, key=lambda row: (row[0][index], -row[1]), reverse=True)
        candidate = next((r for r in ranked if tuple(p['id'] for p in r[2]) not in chosen), None)
        if candidate is None:
            break
        ratings, total, parts = candidate
        ids = [p['id'] for p in parts]
        chosen.add(tuple(ids))
        plans.append({'strategy': strategy, 'title': title, 'ids': ids,
                      'pricing': calculate_price(ids, list(owned), budget), 'compatibility': check_parts(parts),
                      'score': round(ratings[index], 1),
                      'reason': {'gaming': ('针对高分辨率提高显卡权重' if high_resolution else '针对电竞提高 CPU 权重' if competitive else '优先考虑 CPU 与显卡的游戏相对指数'),
                                 'balanced': ('针对剪辑需求提高创作、内存和存储权重' if focused_creator else '兼顾游戏、创作、内存及存储'),
                                 'value': '以每元综合相对性能为优化目标'}[strategy]})
    return {'budget': budget, 'usage': usage, 'owned_ids': sorted(owned), 'plans': plans,
            'minimum_budget': cheapest, 'message': '已在参考价预算内选出兼容配置。'}


def export_csv(plan):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(['方案', plan['title']])
    writer.writerow(['配件类别', '型号', '参考单价（元）', '新购支出（元）', '状态'])
    for item in plan['pricing']['items']:
        writer.writerow([item['category'], item['name'], item['reference_price'], item['cost'], '已有' if item['owned'] else '新购'])
    writer.writerow(['总支出', '', '', plan['pricing']['total']])
    writer.writerow(['兼容性', plan['compatibility']['status']])
    writer.writerow(['说明', PRICE_LABEL])
    return out.getvalue().encode('utf-8-sig')
