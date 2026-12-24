"""V2 推荐器：明确需求、基础兼容性、受预算约束的多目标候选搜索。"""
from functools import lru_cache
from itertools import product

from config.constants import CATEGORIES, STRATEGIES
from config.settings import CATALOG_VERSION
from services.database import catalog
from services.hardware_service import calculate_price, check_parts, power_requirement, resolve_parts
from services.requirements import RESOLUTIONS, WORKLOADS, demand_profile, targets


def clamp(value):
    return max(0, min(100, value))


def core_metrics(cpu, gpu, ram, ssd, goal):
    """游戏评分采用受另一核心配件限制的有效指数，创作评分按用途容量目标饱和。"""
    ratio = goal['cpu_gpu_ratio']
    effective_cpu = min(cpu['game'], gpu['game'] * ratio + 8)
    effective_gpu = min(gpu['game'], cpu['game'] / ratio + 8)
    cpu_normalized = min(100, effective_cpu / ratio)
    cpu_weight = .55 if ratio > 1.2 else .42 if ratio > .9 else .30
    game = (cpu_normalized * cpu_weight + effective_gpu * (1 - cpu_weight)) * .94
    game += min(ram['capacity'] / 16, 1.8) * 2.5 + min(ssd['capacity'] / 1000, 1) * 1.5
    # 防止固定显卡后将预算投入几乎无附加游戏收益的超高端 CPU。
    game -= max(0, cpu['game'] - gpu['game'] * ratio - 10) * .18
    ram_ratio = min(1.0, ram['capacity'] / goal['ram_target'])
    storage_ratio = min(1.0, ssd['capacity'] / goal['storage_target'])
    creation = .44 * cpu['creator'] + .34 * gpu['creator'] + 13 * ram_ratio + 9 * storage_ratio
    balance = 100 - abs(cpu['game'] - gpu['game'] * ratio) / max(35, gpu['game'] * ratio) * 100
    return {'gaming': clamp(game), 'creator': clamp(creation), 'balance': clamp(balance),
            'memory_fit': ram_ratio * 100, 'storage_fit': storage_ratio * 100}


def upgrade_index(cpu, gpu, mb, psu, case, cooler):
    platform = {'AM5': 82, 'AM4': 43, 'LGA1700': 52}.get(cpu['socket'], 40)
    spare_power = max(0, psu['watts'] - power_requirement(cpu, gpu))
    power = min(100, 30 + spare_power / 3)
    storage = min(100, mb['capacity'] * 33)
    space = min(100, 45 + max(0, case['length'] - gpu['length']) / 2)
    thermal = min(100, 45 + max(0, cooler['watts'] - cpu['watts']) / 2)
    return clamp(.42 * platform + .18 * power + .20 * storage + .12 * space + .08 * thermal)


def optimize_builds(budget, owned_ids=None, usage='', demand=None):
    if not isinstance(budget, int) or budget <= 0:
        raise ValueError('请提供大于零的整数预算。')
    demand = demand or demand_profile(usage)
    goal = targets(demand)
    owned_parts = resolve_parts(owned_ids or [])
    owned = {p['id'] for p in owned_parts}
    locked = {p['category']: p for p in owned_parts}
    groups = {c: [locked[c]] if c in locked else [] for c in CATEGORIES}
    for part in catalog():
        if part['category'] not in locked:
            groups[part['category']].append(part)

    def cost(part):
        return 0 if part['id'] in owned else part['price']

    lookup = {p['id']: p for values in groups.values() for p in values}

    @lru_cache(maxsize=None)
    def support_options(cpu_id, gpu_id, memory):
        cpu, gpu = lookup[cpu_id], lookup[gpu_id]
        required = power_requirement(cpu, gpu)
        boards = [p for p in groups['motherboard'] if p['socket'] == cpu['socket'] and p['memory'] == memory
                  and (not p.get('board_limit') or p['board_limit'] >= cpu['watts']) and p['capacity'] >= 1]
        power_supplies = [p for p in groups['psu'] if p['watts'] >= required and p['connectors'] >= gpu['connectors']]
        coolers = [p for p in groups['cooler'] if cpu['socket'] in p['socket'].split('|') and p['watts'] >= cpu['watts']]
        variants = []
        for mb, psu, case, cooler in product(boards, power_supplies, groups['case'], coolers):
            if mb['form'] not in case['form'].split('|') or gpu['length'] > case['length'] or cooler['height'] > case['height']:
                continue
            support = (mb, psu, case, cooler)
            variants.append((sum(cost(p) for p in support), upgrade_index(cpu, gpu, *support), support))
        # 支撑配件只保留价格 / 升级指数的 Pareto 前沿；更贵且指数不高的组合没有优势。
        frontier = []
        best_upgrade = -1
        for entry in sorted(variants, key=lambda x: (x[0], -x[1])):
            if entry[1] > best_upgrade + .001:
                frontier.append(entry)
                best_upgrade = entry[1]
        return frontier

    candidates = []
    cheapest = None
    feasible_count = 0
    for cpu, gpu, ram, ssd in product(groups['cpu'], groups['gpu'], groups['ram'], groups['ssd']):
        core_cost = sum(cost(p) for p in (cpu, gpu, ram, ssd))
        core = core_metrics(cpu, gpu, ram, ssd, goal)
        for support_cost, upgrade, (mb, psu, case, cooler) in support_options(cpu['id'], gpu['id'], ram['memory']):
            total = core_cost + support_cost
            feasible_count += 1
            if cheapest is None or total < cheapest:
                cheapest = total
            if total > budget:
                continue
            game, creator = core['gaming'], core['creator']
            weight = goal['creator_weight']
            quality = (.91 * (game * (1 - weight) + creator * weight) + .09 * upgrade)
            fit = min(100, game / max(1, goal['gaming_target']) * 100)
            if demand['workload'] in ('mixed', 'creator'):
                fit = .60 * fit + .25 * core['memory_fit'] + .15 * core['storage_fit']
            if demand['workload'] == 'office':
                # 日常任务不需要追求极高的游戏指数。
                quality = min(65, game) * .65 + min(70, creator) * .25 + upgrade * .10
            metrics = core | {'upgrade': upgrade, 'overall': quality, 'fit': fit, 'value': quality * 1000 / max(total, 500)}
            # 三个排序目标分别权衡性能、创作、成本；高档支撑件只在产生明显升级收益时入选。
            rankings = {'gaming': game + .04 * creator + .055 * upgrade - total / 480,
                        'balanced': quality - total / 750,
                        'value': metrics['value']}
            parts = (cpu, mb, gpu, ram, ssd, psu, case, cooler)
            candidates.append((rankings, metrics, total, parts))

    base = {'budget': budget, 'usage': usage, 'demand': demand, 'targets': goal, 'owned_ids': sorted(owned),
            'minimum_budget': cheapest, 'catalog_version': CATALOG_VERSION,
            'search_stats': {'compatible_candidates': feasible_count, 'affordable_candidates': len(candidates)}}
    if not candidates:
        return base | {'plans': [], 'message': ('已有配件之间或与当前目录无法组成完整兼容配置。' if cheapest is None
                                              else f'当前参考目录的最低可行新购预算为 {cheapest} 元。')}

    best_quality = max(entry[1]['overall'] for entry in candidates)
    best_fit = max(entry[1]['fit'] for entry in candidates)
    selected_ids = set()
    selected_cores = set()
    plans = []
    for strategy, title in STRATEGIES.items():
        pool = candidates
        if strategy == 'value':
            # 价格性能比先满足一个相对需求下限，避免单纯追求最便宜方案。
            pool = [entry for entry in candidates if entry[1]['overall'] >= best_quality * .74 and entry[1]['fit'] >= best_fit * .76] or candidates
        ranked = sorted(pool, key=lambda entry: (entry[0][strategy], -entry[2]), reverse=True)
        fresh = [entry for entry in ranked if tuple(p['id'] for p in entry[3]) not in selected_ids]
        if not fresh:
            break
        winner = fresh[0]
        # 优先选核心配置不同且目标分数接近最佳的方案，三套策略便于比较。
        for entry in fresh:
            core_ids = tuple(entry[3][i]['id'] for i in (0, 2, 3, 4))
            if core_ids not in selected_cores and entry[0][strategy] >= winner[0][strategy] * .96:
                winner = entry
                break
        rankings, metrics, total, parts = winner
        ids = [p['id'] for p in parts]
        selected_ids.add(tuple(ids))
        selected_cores.add(tuple(ids[i] for i in (0, 2, 3, 4)))
        pricing = calculate_price(ids, list(owned), budget)
        report = check_parts(parts)
        assert report['status'] == '基础规则通过' and pricing['within_budget']
        reasons = {'gaming': f"针对 {RESOLUTIONS[demand['resolution']]} {'电竞高刷' if demand['workload'] == 'esports' else '游戏'}平衡 CPU / 显卡，限制过度配置",
                   'balanced': f"按{WORKLOADS[demand['workload']]}需求平衡游戏、创作、容量与升级空间",
                   'value': '在相对需求下限内选择每千元综合指数更高的组合'}
        warnings = []
        if metrics['gaming'] < goal['gaming_target'] and demand['workload'] != 'office':
            warnings.append('游戏相对指数低于该分辨率的课堂目标，可增加预算或降低画质需求。')
        if metrics['memory_fit'] < 100:
            warnings.append(f"内存低于当前用途的建议目标 {goal['ram_target']}GB。")
        if metrics['storage_fit'] < 100:
            warnings.append(f"固态容量低于当前用途的建议目标 {goal['storage_target']}GB。")
        plans.append({'strategy': strategy, 'title': title, 'ids': ids, 'pricing': pricing,
                      'compatibility': report, 'score': round(rankings[strategy], 1), 'reason': reasons[strategy],
                      'metrics': {k: round(v, 1) for k, v in metrics.items()}, 'warnings': warnings,
                      'allocation': [{'category': p['category'], 'name': CATEGORIES[p['category']], 'cost': cost(p),
                                      'share': round(cost(p) / max(total, 1) * 100, 1)} for p in parts]})
    return base | {'plans': plans, 'message': '已按结构化需求从兼容候选中选出预算内的多目标配置。'}
