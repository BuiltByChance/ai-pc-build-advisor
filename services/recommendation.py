"""V2 推荐器：明确需求、基础兼容性、受预算约束的多目标候选搜索。"""
from functools import lru_cache
from itertools import product

from config.constants import CATEGORIES, STRATEGIES
from config.settings import CATALOG_VERSION
from services.database import catalog, revision
from services.hardware_service import (quote_parts, check_parts, power_requirement, resolve_parts,
                                       board_memory_fits, gpu_connectors_fit, case_gpu_fits, case_psu_fits)
from services.requirements import RESOLUTIONS, WORKLOADS, demand_profile, targets
from services.constraints import constraints_dict, describe_constraints, meets_constraint, preference_bonus, hardware_brand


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


def metrics_for(core, upgrade, total, goal, demand):
    game, creator = core['gaming'], core['creator']
    weight = goal['creator_weight']
    quality = .91 * (game * (1 - weight) + creator * weight) + .09 * upgrade
    fit = min(100, game / max(1, goal['gaming_target']) * 100)
    if demand['workload'] in ('mixed', 'creator'):
        fit = .60 * fit + .25 * core['memory_fit'] + .15 * core['storage_fit']
    if demand['workload'] == 'office':
        quality = min(65, game) * .65 + min(70, creator) * .25 + upgrade * .10
    return core | {'upgrade': upgrade, 'overall': quality, 'fit': fit, 'value': quality * 1000 / max(total, 500)}


def plan_warnings(metrics, goal, demand):
    warnings=[]
    if metrics['gaming'] < goal['gaming_target'] and demand['workload'] != 'office':
        warnings.append('游戏相对指数低于该分辨率的课堂目标，可增加预算或降低画质需求。')
    if metrics['memory_fit'] < 100:
        warnings.append(f"内存低于当前用途的建议目标 {goal['ram_target']}GB。")
    if metrics['storage_fit'] < 100:
        warnings.append(f"固态容量低于当前用途的建议目标 {goal['storage_target']}GB。")
    return warnings


def baseline_report(parts, goal, workload):
    by = {p['category']: p for p in parts}
    missing = [CATEGORIES[c] for c in CATEGORIES if c not in by]
    metrics = None
    if not missing:
        metrics = core_metrics(by['cpu'], by['gpu'], by['ram'], by['ssd'], goal)
        metrics['upgrade'] = upgrade_index(by['cpu'], by['gpu'], by['motherboard'], by['psu'], by['case'], by['cooler'])
        weight = goal['creator_weight']
        metrics['overall'] = .91 * (metrics['gaming'] * (1 - weight) + metrics['creator'] * weight) + .09 * metrics['upgrade']
        if workload == 'office':
            metrics['overall'] = min(65, metrics['gaming']) * .65 + min(70, metrics['creator']) * .25 + metrics['upgrade'] * .10
        metrics = {k: round(v, 1) for k, v in metrics.items()}
    return {'parts': [{'id': p['id'], 'category': p['category'], 'name': p['name']} for p in parts],
            'missing': missing, 'complete': not missing, 'metrics': metrics, 'compatibility': check_parts(parts)}


def bounded_groups(groups, cost, budget, goal, owned):
    """Consider every priced SKU; keep diverse, budget-aware representatives for search."""
    def portfolio(parts, grouping, objectives):
        buckets = {}
        for part in parts:
            buckets.setdefault(grouping(part), []).append(part)
        chosen = {p['id']: p for p in parts if p['id'] in owned}
        for values in buckets.values():
            for objective in objectives:
                winner = min(values, key=lambda p: (objective(p), cost(p), p['id']))
                chosen[winner['id']] = winner
        return list(chosen.values())

    def affordable_performance(limit, key):
        return lambda p: (cost(p) > budget * limit, -p[key] if cost(p) <= budget * limit else cost(p))

    reduced = dict(groups)
    reduced['cpu'] = portfolio(groups['cpu'], lambda p: p['socket'], (
        cost, lambda p: p['watts'], lambda p: -p['game'], lambda p: -p['creator'],
        affordable_performance(.25, 'game'), affordable_performance(.40, 'creator'),
        lambda p: -p['game'] / max(300, cost(p)),
    ))
    reduced['gpu'] = portfolio(groups['gpu'], hardware_brand, (
        cost, lambda p: p['length'], lambda p: p['watts'], lambda p: -p['game'], lambda p: -p['creator'],
        affordable_performance(.35, 'game'), affordable_performance(.55, 'game'),
        affordable_performance(.75, 'creator'), lambda p: -p['game'] / max(400, cost(p)),
    ))
    reduced['ram'] = portfolio(groups['ram'], lambda p: p['memory'], (
        cost, lambda p: (p['capacity'] < goal['ram_target'], abs(p['capacity']-goal['ram_target'])),
        lambda p: (p['capacity'] < 32, abs(p['capacity']-32)),
        lambda p: (p['capacity'] < 64, abs(p['capacity']-64)),
        lambda p: -p['capacity'], lambda p: p.get('ram_modules', 2),
    ))
    reduced['ssd'] = portfolio(groups['ssd'], lambda p: 0, (
        cost, lambda p: (p['capacity'] < goal['storage_target'], abs(p['capacity']-goal['storage_target'])),
        lambda p: (p['capacity'] < 1000, abs(p['capacity']-1000)),
        lambda p: (p['capacity'] < 2000, abs(p['capacity']-2000)),
        lambda p: -p['capacity'],
    ))
    reduced['motherboard'] = portfolio(groups['motherboard'], lambda p: (p['socket'], p['memory'], p['form']), (
        cost, lambda p: -p.get('board_limit', 0), lambda p: -p['capacity'],
        lambda p: -p.get('ram_max_gb', 0), lambda p: -p.get('ram_slots', 0),
    ))
    reduced['psu'] = portfolio(groups['psu'], lambda p: (p['watts']//200, bool(p.get('psu_16pin'))), (
        cost, lambda p: -p['watts'], lambda p: -p['connectors'], lambda p: p.get('psu_length', 180),
    ))
    reduced['case'] = portfolio(groups['case'], lambda p: tuple(sorted(p['form'].split('|'))), (
        cost, lambda p: -p['length'], lambda p: -p['height'], lambda p: -p.get('case_psu_max', 0),
        lambda p: -p.get('case_slots', 0),
    ))
    return reduced


def optimize_builds(budget, owned_ids=None, usage='', demand=None, constraints=None, upgrade_mode=False, replaceable_ids=None, reranker=None):
    if not isinstance(budget, int) or budget <= 0:
        raise ValueError('请提供大于零的整数预算。')
    demand = demand or demand_profile(usage)
    goal = targets(demand)
    rules = constraints_dict(constraints)
    catalog_revision = revision('catalog')
    available_budget = max(0, budget - rules['reserve'])
    owned_parts = resolve_parts(owned_ids or [])
    owned = {p['id'] for p in owned_parts}
    unlocked = set(replaceable_ids or []) if upgrade_mode else set()
    if not unlocked.issubset(owned):
        raise ValueError('允许替换的型号必须属于已有配件。')
    original = {p['category']: p for p in owned_parts}
    baseline = baseline_report(owned_parts, goal, demand['workload']) if upgrade_mode else None
    locked = {p['category']: p for p in owned_parts if p['id'] not in unlocked}
    base = {'budget': budget, 'purchase_budget': available_budget, 'usage': usage, 'demand': demand, 'targets': goal,
            'owned_ids': sorted(owned), 'constraints': rules, 'constraint_labels': describe_constraints(rules),
            'upgrade_mode': upgrade_mode, 'replaceable_ids': sorted(unlocked), 'baseline': baseline,
            'catalog_version': CATALOG_VERSION, 'catalog_revision': catalog_revision, 'minimum_budget': None,
            'search_stats': {'compatible_candidates': 0, 'affordable_candidates': 0}}
    if upgrade_mode and baseline['missing']:
        return base | {'plans': [], 'message': '升级前请补齐旧电脑的' + '、'.join(baseline['missing']) + '型号，以免把已有配件误算为新购。'}
    if upgrade_mode and not unlocked:
        return base | {'plans': [], 'message': '请在升级设置中选择至少一个允许更换的已有配件，其余会保持锁定。'}
    if rules['reserve'] > budget:
        return base | {'plans': [], 'message': f"预留预算 {rules['reserve']} 元高于总预算 {budget} 元，请调整。"}
    conflicts = [p['name'] for p in locked.values() if not meets_constraint(p, rules)]
    if conflicts:
        return base | {'plans': [], 'message': '锁定配件与强制约束冲突：' + '、'.join(conflicts) + '。请调整约束或明确允许更换。'}
    groups = {c: [locked[c]] if c in locked else [] for c in CATEGORIES}
    for part in catalog():
        if part['category'] not in locked and meets_constraint(part, rules):
            groups[part['category']].append(part)
    for part in owned_parts:
        if part.get('archived') and part['category'] not in locked and meets_constraint(part, rules):
            groups[part['category']].append(part)
    empty = [CATEGORIES[c] for c, values in groups.items() if not values]
    if empty:
        return base | {'plans': [], 'message': '当前目录中没有满足强制条件的' + '、'.join(empty) + '，可调整对应限制。'}

    def cost(part):
        return 0 if part['id'] in owned else part['price']

    original_counts = {category: len(parts) for category, parts in groups.items()}
    bounded = sum(original_counts.values()) > 200
    if bounded:
        groups = bounded_groups(groups, cost, available_budget, goal, owned)
    lookup = {p['id']: p for values in groups.values() for p in values}

    @lru_cache(maxsize=None)
    def support_options(cpu_id, gpu_id, memory, ram_capacity, ram_modules):
        cpu, gpu = lookup[cpu_id], lookup[gpu_id]
        required = power_requirement(cpu, gpu)
        boards = [p for p in groups['motherboard'] if board_memory_fits(cpu, p, memory, ram_capacity, ram_modules)]
        power_supplies = [p for p in groups['psu'] if p['watts'] >= required and gpu_connectors_fit(gpu, p)]
        coolers = [p for p in groups['cooler'] if cpu['socket'] in p['socket'].split('|') and p['watts'] >= cpu['watts']]
        variants = []
        if bounded:
            def efficient(parts, metric):
                front = []
                best = -1
                for p in sorted(parts, key=lambda p: (cost(p), -metric(p), p['id'])):
                    if metric(p) > best:
                        front.append(p)
                        best = metric(p)
                return front
            for case in groups['case']:
                if not case_gpu_fits(case, gpu):
                    continue
                mb_choices = efficient([p for p in boards if p['form'] in case['form'].split('|')], lambda p: min(100, p['capacity']*33))
                psu_choices = efficient([p for p in power_supplies if case_psu_fits(case, p)], lambda p: min(100, 30+(p['watts']-required)/3))
                cooler_choices = efficient([p for p in coolers if p['height'] <= case['height']], lambda p: min(100, 45+(p['watts']-cpu['watts'])/2))
                for mb, psu, cooler in product(mb_choices, psu_choices, cooler_choices):
                    support = (mb, psu, case, cooler)
                    variants.append((sum(cost(p) for p in support), upgrade_index(cpu, gpu, *support), support))
        else:
            for mb, psu, case, cooler in product(boards, power_supplies, groups['case'], coolers):
                if mb['form'] not in case['form'].split('|') or not case_gpu_fits(case, gpu) or cooler['height'] > case['height'] or not case_psu_fits(case, psu):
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
    detailed_memory = bounded or any(p.get('ram_max_gb') for p in groups['motherboard'])
    for cpu, gpu, ram, ssd in product(groups['cpu'], groups['gpu'], groups['ram'], groups['ssd']):
        core_cost = sum(cost(p) for p in (cpu, gpu, ram, ssd))
        core = core_metrics(cpu, gpu, ram, ssd, goal)
        capacity = ram['capacity'] if detailed_memory else 0
        modules = ram.get('ram_modules', 0)
        for support_cost, upgrade, (mb, psu, case, cooler) in support_options(cpu['id'], gpu['id'], ram['memory'], capacity, modules):
            parts = (cpu, mb, gpu, ram, ssd, psu, case, cooler)
            if upgrade_mode and not any(p['id'] != original[p['category']]['id'] for p in parts):
                continue
            total = core_cost + support_cost
            feasible_count += 1
            if cheapest is None or total < cheapest:
                cheapest = total
            if total > available_budget:
                continue
            game, creator = core['gaming'], core['creator']
            metrics = metrics_for(core, upgrade, total, goal, demand)
            quality = metrics['overall']
            # 三个排序目标分别权衡性能、创作、成本；高档支撑件只在产生明显升级收益时入选。
            rankings = {'gaming': game + .04 * creator + .055 * upgrade - total / 480,
                        'balanced': quality - total / 750,
                        'value': metrics['value']}
            bonus = preference_bonus(cpu, gpu, rules)
            if upgrade_mode:
                old = baseline['metrics']
                relevant = 'creator' if demand['workload'] == 'creator' else 'gaming'
                if metrics[relevant] <= old[relevant] + .05 and upgrade <= old['upgrade'] + .05 and quality <= old['overall'] + .05:
                    continue
                rankings = {'gaming': metrics[relevant] - old[relevant] + .12 * (quality - old['overall']) - total / 700,
                            'balanced': .55 * quality + .45 * upgrade - total / 850,
                            'value': -total}
            for strategy in rankings:
                if strategy != 'value' or not upgrade_mode:
                    rankings[strategy] += bonus
            metrics['preference_bonus'] = bonus
            candidates.append((rankings, metrics, total, parts))

    base['minimum_budget'] = None if cheapest is None else cheapest + rules['reserve']
    base['search_stats'] = {'compatible_candidates': feasible_count, 'affordable_candidates': len(candidates),
                            'catalog_candidates': original_counts, 'search_pool': {c:len(v) for c,v in groups.items()}, 'bounded': bounded}
    if not candidates:
        message = ('锁定配件、强制约束和当前候选范围未找到完整兼容配置。' if cheapest is None
                   else f'当前{"候选搜索" if bounded else "参考目录"}最低所需总预算（含预留）为 {cheapest + rules["reserve"]} 元。')
        if upgrade_mode and cheapest is not None and cheapest <= available_budget:
            message = '当前允许更换的配件中没有找到预算内且具备相对性能或升级空间收益的组合，请扩大允许更换范围或调整预算。'
        return base | {'plans': [], 'message': message}

    best_quality = max(entry[1]['overall'] for entry in candidates)
    best_fit = max(entry[1]['fit'] for entry in candidates)
    selected_ids = set()
    selected_cores = set()
    plans = []
    titles = {'gaming': '性能提升优先', 'balanced': '长期升级空间优先', 'value': '最小成本升级'} if upgrade_mode else STRATEGIES

    def materialize(entry, strategy):
        rankings, metrics, total, parts = entry
        ids = [p['id'] for p in parts]
        pricing = quote_parts(parts, list(owned), budget)
        report = check_parts(parts)
        if (report['status'] != '基础规则通过' or pricing['total'] > available_budget
                or pricing['total'] != total or not set(p['id'] for p in locked.values()).issubset(ids)
                or not all(meets_constraint(p, rules) for p in parts)):
            raise ValueError('候选配置未通过价格、锁定配件或兼容性校验。')
        reasons = {'gaming': f"针对 {RESOLUTIONS[demand['resolution']]} {'电竞高刷' if demand['workload'] == 'esports' else '游戏'}平衡 CPU / 显卡，限制过度配置",
                   'balanced': f"按{WORKLOADS[demand['workload']]}需求平衡游戏、创作、容量与升级空间",
                   'value': '在相对需求下限内选择每千元综合指数更高的组合'}
        if upgrade_mode:
            reasons = {'gaming': '优先提高当前用途的相对性能指数并控制新购支出',
                       'balanced': '兼顾性能改善、电源余量、平台和扩展空间', 'value': '满足相对需求下限后，优先最小化本次升级成本'}
        warnings = plan_warnings(metrics, goal, demand)
        changes = [{'category': CATEGORIES[p['category']], 'old_id': original[p['category']]['id'],
                    'old_name': original[p['category']]['name'], 'new_id': p['id'], 'new_name': p['name'],
                    'status': '保留' if p['id'] in owned else '更换', 'cost': cost(p)} for p in parts] if upgrade_mode else []
        gains = {key: round(metrics[key] - baseline['metrics'][key], 1) for key in ('gaming', 'creator', 'upgrade', 'overall')} if upgrade_mode else {}
        evidence = [{'id': p['id'], 'name': p['name'], 'render_benchmark': p['benchmark'],
                     'game_measurements': p.get('game_measurements', []), 'score_basis': p.get('score_basis')}
                    for p in parts if p.get('benchmark')]
        return {'strategy': strategy, 'title': titles[strategy], 'ids': ids, 'pricing': pricing,
                'compatibility': report, 'score': round(rankings[strategy], 1), 'reason': reasons[strategy],
                'metrics': {k: round(v, 1) for k, v in metrics.items()}, 'warnings': warnings,
                'changes': changes, 'gains': gains, 'benchmark_evidence': evidence,
                'allocation': [{'category': p['category'], 'name': CATEGORIES[p['category']], 'cost': cost(p),
                                'share': round(cost(p) / max(total, 1) * 100, 1)} for p in parts]}

    ranked_pools = {}
    default_entries = {}
    for strategy in titles:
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
            if core_ids not in selected_cores and entry[0][strategy] >= winner[0][strategy] - abs(winner[0][strategy]) * .04:
                winner = entry
                break
        rankings, metrics, total, parts = winner
        ids = [p['id'] for p in parts]
        selected_ids.add(tuple(ids))
        selected_cores.add(tuple(ids[i] for i in (0, 2, 3, 4)))
        plans.append(materialize(winner, strategy))
        if reranker is not None:
            ranked_pools[strategy] = ranked
            default_entries[strategy] = winner

    if reranker is not None:
        from services.recommendation_rerank import select_ranked_plans
        # Retain the three algorithm defaults and offer a bounded, disjoint shortlist per strategy.
        groups = {}
        reserved = set(selected_ids)
        for default in plans:
            strategy = default['strategy']
            winner = default_entries[strategy]
            alternatives = [default]
            cores = {tuple(default['ids'][i] for i in (0, 2, 3, 4))}
            cutoff = winner[0][strategy] - max(1.0, abs(winner[0][strategy]) * .08)
            # Prefer distinct CPU/GPU/memory/storage combinations, then fill with support variants.
            for distinct_core in (True, False):
                for entry in ranked_pools[strategy]:
                    if len(alternatives) >= 4 or entry[0][strategy] < cutoff:
                        break
                    ids = tuple(p['id'] for p in entry[3])
                    core_ids = tuple(ids[i] for i in (0, 2, 3, 4))
                    if ids in reserved or (distinct_core and core_ids in cores):
                        continue
                    try:
                        alternative = materialize(entry, strategy)
                    except ValueError:
                        continue
                    alternatives.append(alternative)
                    reserved.add(ids)
                    cores.add(core_ids)
            groups[strategy] = [{'id': f'{strategy}-{i:02d}', 'plan': plan} for i, plan in enumerate(alternatives, 1)]
        plans, audit = select_ranked_plans(groups, base, reranker)
        base['rerank'] = audit
    return base | {'plans': plans, 'message': '已按结构化需求从兼容候选中选出预算内的多目标配置。'}
