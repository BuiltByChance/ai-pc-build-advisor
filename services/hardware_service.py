"""纯业务逻辑：硬件查询、价格计算和可解释兼容性检查。"""
import csv
import io
import math
import re
from config.constants import CATEGORIES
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
        if needle and needle != normalize(part['id']) and not any(needle in normalize(str(part.get(key) or '')) for key in ('name','part_number','upc')):
            continue
        rows.append(part)
    return rows


def resolve_parts(ids):
    lookup = {p['id']: p for p in catalog(include_archived=True)}
    unknown = [i for i in ids if i not in lookup]
    if unknown:
        raise ValueError('目录中没有这些 ID：' + ', '.join(unknown))
    parts = [lookup[i] for i in ids]
    categories = [p['category'] for p in parts]
    if len(categories) != len(set(categories)):
        raise ValueError('每类硬件仅支持一个演示配件或套装，请确认是否有重复选择。')
    return parts


def calculate_price(ids, owned_ids=None, budget=None):
    return quote_parts(resolve_parts(ids), owned_ids, budget)


def quote_parts(parts, owned_ids=None, budget=None):
    owned = set(owned_ids or [])
    lines = [{'id': p['id'], 'category': CATEGORIES[p['category']], 'name': p['name'],
              'reference_price': p['price'], 'cost': 0 if p['id'] in owned else p['price'],
              'price_source': p.get('price_source'), 'price_date': p.get('price_date'),
              'price_source_url': p.get('price_source_url'), 'specification_url': p.get('specification_url'),
              'owned': p['id'] in owned} for p in parts]
    total = sum(p['cost'] for p in lines)
    return {'items': lines, 'total': total, 'reference_total': sum(p['reference_price'] for p in lines),
            'budget': budget, 'remaining': None if budget is None else budget - total,
            'within_budget': None if budget is None else total <= budget, 'price_note': PRICE_LABEL}


def power_requirement(cpu, gpu):
    return max(math.ceil((cpu['watts'] + gpu['watts'] + 60) * 1.25), gpu.get('psu_minimum', 0))


def board_memory_fits(cpu, board, memory, capacity=0, modules=0):
    return (board['socket'] == cpu['socket'] and board['memory'] == memory
            and (not cpu.get('memory_types') or memory in cpu['memory_types'])
            and (not board.get('board_limit') or board['board_limit'] >= cpu['watts'])
            and (not board.get('ram_max_gb') or capacity <= board['ram_max_gb'])
            and (not board.get('ram_slots') or modules <= board['ram_slots'])
            and board['capacity'] >= 1)


def gpu_connectors_fit(gpu, psu):
    if 'gpu_16pin' in gpu:
        native = gpu['gpu_16pin']
        if native and psu.get('psu_16pin', 0) < native:
            return False
        return psu.get('psu_pcie_8', psu['connectors']) >= gpu.get('gpu_6pin', 0) + gpu.get('gpu_8pin', 0)
    return psu['connectors'] >= gpu['connectors']


def case_gpu_fits(case, gpu):
    return (gpu['length'] <= case['length'] and (not case.get('case_slots') or not gpu.get('gpu_slots')
                                                or math.ceil(gpu['gpu_slots']) <= case['case_slots']))


def case_psu_fits(case, psu):
    return not case.get('case_psu_max') or not psu.get('psu_length') or psu['psu_length'] <= case['case_psu_max']


def check_parts(parts):
    by = {p['category']: p for p in parts}
    cpu, mb, gpu, ram, ssd, psu, case, cooler = (by.get(x) for x in CATEGORIES)
    checks = []

    def rule(name, passed, detail):
        checks.append({'rule': name, 'status': '通过' if passed else '不通过', 'detail': detail})

    if cpu and mb:
        rule('CPU / 主板插槽', cpu['socket'] == mb['socket'], f"{cpu['socket']} / {mb['socket']}")
        if mb.get('board_limit'):
            rule('CPU / 主板供电余量', cpu['watts'] <= mb['board_limit'],
                 f"CPU 估计 {cpu['watts']} W，主板演示负载上限 {mb['board_limit']} W")
    if mb and ram:
        rule('主板 / 内存类型', mb['memory'] == ram['memory'], f"{mb['memory']} / {ram['memory']}")
        if mb.get('ram_max_gb'):
            rule('主板 / 内存最大容量', ram['capacity'] <= mb['ram_max_gb'], f"{ram['capacity']} GB / 主板最大 {mb['ram_max_gb']} GB")
        if mb.get('ram_slots') and ram.get('ram_modules'):
            rule('内存条数 / DIMM 插槽', ram['ram_modules'] <= mb['ram_slots'], f"{ram['ram_modules']} 条 / {mb['ram_slots']} 槽")
    if cpu and ram and cpu.get('memory_types'):
        rule('CPU / 内存支持', ram['memory'] in cpu['memory_types'], '支持 ' + ' / '.join(cpu['memory_types']))
    if mb and case:
        rule('主板 / 机箱板型', mb['form'] in case['form'].split('|'), f"{mb['form']} / 支持 {case['form']}")
    if gpu and case:
        rule('显卡 / 机箱长度', gpu['length'] <= case['length'], f"显卡 {gpu['length']} mm，限长 {case['length']} mm")
        if case.get('case_slots') and gpu.get('gpu_slots'):
            rule('显卡 / 机箱扩展槽', case_gpu_fits(case, gpu), f"显卡 {gpu['gpu_slots']} 槽，机箱 {case['case_slots']} 槽")
    if cooler and case:
        rule('散热器 / 机箱限高', cooler['height'] <= case['height'], f"散热器 {cooler['height']} mm，限高 {case['height']} mm")
    if cooler and cpu:
        rule('散热器 / CPU 插槽', cpu['socket'] in cooler['socket'].split('|'), f"CPU {cpu['socket']}，支持 {cooler['socket']}")
        rule('散热能力', cooler['watts'] >= cpu['watts'], f"CPU 估计 {cpu['watts']} W，散热能力 {cooler['watts']} W")
    if cpu and gpu and psu:
        required = power_requirement(cpu, gpu)
        rule('电源额定功率', psu['watts'] >= required, f"建议至少 {required} W，当前 {psu['watts']} W")
    if gpu and psu:
        rule('显卡供电接头', gpu_connectors_fit(gpu, psu), f"需要 {gpu['connectors']}，提供 {psu['connectors']}；已知原生 16-pin 类型单独核对")
    if case and psu and case.get('case_psu_max') and psu.get('psu_length'):
        rule('电源 / 机箱限长', case_psu_fits(case, psu), f"电源 {psu['psu_length']} mm / 限长 {case['case_psu_max']} mm")
    if mb and ssd:
        rule('主板 M.2 插槽', mb['capacity'] >= 1, f"主板提供 {mb['capacity']} 个 M.2 插槽")
    missing = [CATEGORIES[c] for c in CATEGORIES if c not in by]
    failed = [c for c in checks if c['status'] == '不通过']
    return {'status': '不兼容' if failed else ('待补齐' if missing else '基础规则通过'),
            'checks': checks, 'missing': missing,
            'note': '演示规则基于目录参数；实物购买前需核对 BIOS、具体 SKU、厂商供电及安装尺寸。'}


def check_compatibility(ids):
    return check_parts(resolve_parts(ids))


def recommend_builds(budget, owned_ids=None, usage='', demand=None, constraints=None, upgrade_mode=False, replaceable_ids=None, reranker=None):
    """V2 分层候选搜索，保持原服务入口及数据格式。"""
    from services.recommendation import optimize_builds
    return optimize_builds(budget, owned_ids, usage, demand, constraints, upgrade_mode, replaceable_ids, reranker)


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
