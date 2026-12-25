"""Interactive, preview-only replacement candidates, followed by explicit atomic confirmation."""
from copy import deepcopy
from itertools import combinations
from config.constants import CATEGORIES
from services import database as db
from services.constraints import constraints_dict, meets_constraint, preference_bonus
from services.hardware_service import check_parts, quote_parts
from services.recommendation import baseline_report, core_metrics, metrics_for, plan_warnings, upgrade_index
from services.requirements import targets


def _context(session_id, build_id, strategy, allow_budget_change=False):
    history=db.build_history(session_id)
    if not history or history[0]['id']!=build_id:
        raise ValueError('请从当前会话的最新方案开始编辑。')
    data=history[0]['data']; profile=db.get_profile(session_id)
    plan=next((p for p in data['plans'] if p['strategy']==strategy),None)
    if not plan: raise ValueError('当前方案不存在。')
    keys=('budget','demand','constraints','owned_ids','upgrade_mode','replaceable_ids')
    for key in keys:
        if key == 'budget' and allow_budget_change:
            continue
        actual=profile[key]; saved=data.get(key,[] if key=='replaceable_ids' else None)
        if key in ('owned_ids','replaceable_ids'):
            same=set(actual)==set(saved or [])
        else: same=actual==saved
        if not same: raise ValueError('当前用户画像已更新，请先重新生成配置，再编辑新方案。')
    revision=db.revision('catalog'); lookup={p['id']:p for p in db.catalog(include_archived=True)
                                           if not p.get('archived') or p['id'] in profile['owned_ids']}
    if not set(plan['ids']).issubset(lookup): raise ValueError('当前目录缺少历史配件，请重新生成方案。')
    return data,profile,plan,revision,lookup


def _metrics(parts,pricing,data):
    by={p['category']:p for p in parts}; demand=data['demand']; goal=targets(demand)
    core=core_metrics(by['cpu'],by['gpu'],by['ram'],by['ssd'],goal)
    upgrade=upgrade_index(by['cpu'],by['gpu'],by['motherboard'],by['psu'],by['case'],by['cooler'])
    metrics=metrics_for(core,upgrade,pricing['total'],goal,demand)
    metrics['preference_bonus']=preference_bonus(by['cpu'],by['gpu'],constraints_dict(data['constraints']))
    return {k:round(v,1) for k,v in metrics.items()}


def _preview(data,profile,plan,lookup,category,replacement):
    current=[lookup[i] for i in plan['ids']]; old=next(p for p in current if p['category']==category)
    candidate=lookup.get(replacement)
    if not candidate or candidate['category']!=category:
        raise ValueError('替换型号须属于相同硬件类别。')
    locked=set(profile['owned_ids'])-set(profile['replaceable_ids'] if profile['upgrade_mode'] else [])
    updated=[candidate if p['category']==category else p for p in current]
    prior=quote_parts(current,profile['owned_ids'],profile['budget']); pricing=quote_parts(updated,profile['owned_ids'],profile['budget'])
    compatibility=check_parts(updated); issues=[]
    if replacement==old['id']: issues.append('请选择不同型号。')
    if old['id'] in locked and replacement!=old['id']: issues.append('当前配件在用户画像中锁定。')
    if not locked.issubset(p['id'] for p in updated): issues.append('不能移除锁定的已有配件。')
    constraints=constraints_dict(profile['constraints']); purchase_budget=max(0,profile['budget']-constraints['reserve'])
    if not all(meets_constraint(p,constraints) for p in updated): issues.append('替换组合与硬性装机约束冲突。')
    if pricing['total']>purchase_budget: issues.append(f'新购支出超出可用预算 {purchase_budget} 元。')
    issues.extend(c['rule']+'：'+c['detail'] for c in compatibility['checks'] if c['status']=='不通过')
    if compatibility['missing']: issues.append('配置不完整。')
    before_metrics=_metrics(current,prior,data); metrics=_metrics(updated,pricing,data)
    gains={key:round(metrics[key]-before_metrics[key],1) for key in ('gaming','creator','upgrade','overall')}
    return {'old':old['name'],'new':candidate['name'],'new_id':candidate['id'],'ids':[p['id'] for p in updated],
            'old_total':prior['total'],'saved_total':plan['pricing']['total'],'new_total':pricing['total'],
            'cost_change':pricing['total']-prior['total'],'remaining':pricing['remaining'],'purchase_budget':purchase_budget,
            'compatibility':compatibility,'issues':issues,'feasible':not issues,'metrics':metrics,'gains':gains,'pricing':pricing}


def replacements(session_id,build_id,strategy,category):
    if category not in CATEGORIES: raise ValueError('未知配件类别。')
    data,profile,plan,revision,lookup=_context(session_id,build_id,strategy)
    original=next(p['id'] for p in lookup.values() if p['id'] in plan['ids'] and p['category']==category)
    candidates=[_preview(data,profile,plan,lookup,category,p['id']) for p in lookup.values() if p['category']==category and p['id']!=original]
    candidates.sort(key=lambda r:(not r['feasible'],-r['gains']['overall'],r['new_total'],r['new_id']))
    if db.revision('catalog')!=revision: raise ValueError('目录价格刚刚更新，请重新预览。')
    return {'revision':revision,'build_id':build_id,'strategy':strategy,'category':category,'candidates':candidates,
            'original':lookup[original]['name']}


def confirm_replacement(session_id,build_id,strategy,category,replacement,expected_revision,expected_total):
    data,profile,source,revision,lookup=_context(session_id,build_id,strategy)
    if revision!=expected_revision: raise ValueError('目录价格已更新，请重新预览。')
    preview=_preview(data,profile,source,lookup,category,replacement)
    if not preview['feasible']: raise ValueError('；'.join(preview['issues']))
    if preview['new_total']!=expected_total: raise ValueError('新购金额已变化，请重新预览并确认。')
    reason=f"用户确认替换：{preview['old']} → {preview['new']}。其余组件保持原方案。"
    return _save_preview(session_id,build_id,strategy,category,data,profile,revision,lookup,preview,
                         '交互式自定义方案',reason,'用户明确确认后保存的兼容自定义方案。')


def _save_preview(session_id,build_id,strategy,category,data,profile,revision,lookup,preview,title,reason,message,adjustment=None):
    parts=[lookup[i] for i in preview['ids']]; goal=targets(data['demand']); owned=set(profile['owned_ids']); baseline=None
    changes=[]; gains={}
    if profile['upgrade_mode']:
        originals={lookup[i]['category']:lookup[i] for i in owned}
        baseline=baseline_report(list(originals.values()),goal,data['demand']['workload'])
        changes=[{'category':CATEGORIES[p['category']],'old_id':originals[p['category']]['id'],'old_name':originals[p['category']]['name'],
                  'new_id':p['id'],'new_name':p['name'],'status':'保留' if p['id'] in owned else '更换','cost':0 if p['id'] in owned else p['price']} for p in parts]
        gains={k:round(preview['metrics'][k]-baseline['metrics'][k],1) for k in ('gaming','creator','upgrade','overall')}
    plan={'strategy':strategy,'title':title,'ids':preview['ids'],'pricing':preview['pricing'],'compatibility':preview['compatibility'],
          'score':preview['metrics']['overall'],'reason':reason,
          'metrics':preview['metrics'],'warnings':plan_warnings(preview['metrics'],goal,data['demand']),'changes':changes,'gains':gains,
          'allocation':[{'category':p['category'],'name':CATEGORIES[p['category']],'cost':0 if p['id'] in owned else p['price'],
                         'share':round((0 if p['id'] in owned else p['price'])/max(preview['new_total'],1)*100,1)} for p in parts]}
    plan['benchmark_evidence']=[{'id':p['id'],'name':p['name'],'render_benchmark':p['benchmark'],
                                 'game_measurements':p.get('game_measurements',[]),'score_basis':p.get('score_basis')}
                                for p in parts if p.get('benchmark')]
    snapshot=deepcopy(data); snapshot.update(plans=[plan],budget=profile['budget'],usage=profile['usage'],catalog_revision=revision,purchase_budget=preview['purchase_budget'],baseline=baseline,
        message=message,search_stats={},minimum_budget=None,
        edit={'source_build':build_id,'source_strategy':strategy,'category':category,'old':preview['old'],'new':preview['new'],'cost_change':preview['cost_change']})
    snapshot.pop('adjustment',None)
    snapshot.pop('rerank',None)
    if adjustment is not None:
        snapshot['adjustment']=adjustment
    expected={key:profile[key] for key in ('budget','demand','owned_ids','constraints','upgrade_mode','replaceable_ids')}
    saved_id=db.save_builds(session_id,snapshot,expected_revision=revision,source_build=build_id,expected_profile=expected)
    return saved_id,snapshot


def adjust_component_price(session_id, build_id, strategy, category, direction, keep_others=False):
    """Choose a directional price replacement, minimizing collateral replacements.

    Search by increasing number of other changed categories. An explicitly
    locked or retained part is never changed. Every complete candidate is
    checked against the same catalog and compatibility rules as the editor.
    """
    if category not in CATEGORIES or direction not in ('higher','lower'):
        raise ValueError('请指定有效的配件类别及更贵或更便宜的方向。')
    data,profile,source,revision,lookup = _context(session_id,build_id,strategy,allow_budget_change=True)
    if not profile['budget']:
        raise ValueError('请先确认当前总预算。')
    current = {lookup[code]['category']:lookup[code] for code in source['ids']}
    if set(current) != set(CATEGORIES):
        raise ValueError('请先生成完整的配置方案。')
    old = current[category]
    owned = set(profile['owned_ids'])
    locked = owned - set(profile['replaceable_ids'] if profile['upgrade_mode'] else [])
    if not locked.issubset({part['id'] for part in current.values()}):
        raise ValueError('当前方案未包含全部锁定配件，请重新生成配置。')
    if old['id'] in locked:
        raise ValueError(f"{old['name']} 是当前锁定的已有配件，请先明确允许更换。")
    rules = constraints_dict(profile['constraints'])
    available = profile['budget'] - rules['reserve']
    if available <= 0:
        raise ValueError('当前预算不足以满足预留金额。')
    direction_label = '更贵' if direction == 'higher' else '更便宜'
    cost = lambda part: 0 if part['id'] in owned else part['price']
    groups = {key: [] for key in CATEGORIES}
    for part in lookup.values():
        if meets_constraint(part,rules):
            groups[part['category']].append(part)
    for key,part in current.items():
        if part['id'] in locked:
            groups[key] = [item for item in groups[key] if item['id']==part['id']]
    targets = [item for item in groups[category] if
               (item['price'] > old['price'] if direction=='higher' else item['price'] < old['price'])]
    if not targets:
        raise ValueError(f"目录中没有符合当前约束、比 {old['name']} {direction_label}的同类型号。")
    if any(not group for group in groups.values()):
        raise ValueError('当前强制条件下缺少某类可用配件，请检查装机约束。')

    # Target candidates and changed categories use deterministic names/IDs for stable ties.
    other = [key for key in CATEGORIES if key != category and current[key]['id'] not in locked]
    alternatives = {key:[item for item in groups[key] if item['id']!=current[key]['id']] for key in other}
    groups[category] = targets
    before = quote_parts(list(current.values()),owned,profile['budget'])
    before_metrics = _metrics(list(current.values()),before,data)
    best = None
    best_rank = None
    visited = 0
    limit = 300000
    exhausted = False

    def consider(parts,total):
        nonlocal best,best_rank
        if direction=='lower' and total>before['total']:
            return
        pricing = quote_parts(parts,owned,profile['budget'])
        metrics = _metrics(parts,pricing,data)
        target = next(part for part in parts if part['category']==category)
        # Price direction is enforced by the candidate group. Within that group,
        # preserve suitability for the user's workload, then prefer lower cost.
        rank = (metrics['overall']+metrics['preference_bonus'],metrics['gaming'],metrics['creator'],-total)
        if best_rank is None or rank > best_rank:
            best_rank=rank
            best=(parts,pricing,metrics,target)

    def search(options,fixed):
        nonlocal visited,exhausted
        if any(not group for group in options):
            return
        # Check all rules that are already decidable from the retained components.
        if check_parts(fixed)['status']=='不兼容':
            return
        minimum=[0]*(len(options)+1)
        for index in range(len(options)-1,-1,-1):
            minimum[index]=minimum[index+1]+min(cost(part) for part in options[index])
        fixed_cost=sum(cost(part) for part in fixed)
        if fixed_cost+minimum[0]>available:
            return

        def visit(index,chosen,total):
            nonlocal visited,exhausted
            if exhausted:
                return
            visited+=1
            if visited>limit:
                exhausted=True
                return
            if total+minimum[index]>available:
                return
            if check_parts(chosen)['status']=='不兼容':
                return
            if index==len(options):
                by={part['category']:part for part in chosen}
                consider([by[key] for key in CATEGORIES],total)
                return
            for part in options[index]:
                visit(index+1,chosen+[part],total+cost(part))
                if exhausted:
                    break
        visit(0,fixed,fixed_cost)

    for count in range(1 if keep_others else len(other)+1):
        for changed in combinations(other,count):
            variable={category,*changed}
            fixed=[part for key,part in current.items() if key not in variable]
            if any(not meets_constraint(part,rules) for part in fixed):
                continue
            options=[targets]+[alternatives[key] for key in changed]
            # Small groups and low-cost candidates are visited first.
            options=[sorted(group,key=lambda p:(cost(p),p['id'])) for group in options]
            options.sort(key=len)
            search(options,fixed)
            if exhausted:
                break
        if best is not None or exhausted:
            break
    if best is None:
        if keep_others:
            raise ValueError(f"其余配件保持不变时，没有预算内且兼容的{direction_label}{CATEGORIES[category]}。原方案已保留。")
        if exhausted:
            raise ValueError('在本次定向搜索范围内，暂未找到预算内且兼容的替换方案。原方案已保留。')
        raise ValueError(f"在当前预算 ¥{profile['budget']:,} 和硬约束下，没有找到兼容的{direction_label}{CATEGORIES[category]}配置。原方案已保留。")

    parts,pricing,metrics,target=best
    report=check_parts(parts)
    if report['status']!='基础规则通过' or pricing['total']>available:
        raise ValueError('定向调整校验失败，请重试。')
    changed=[{'category':CATEGORIES[part['category']],'category_id':part['category'],
              'old_id':current[part['category']]['id'],'new_id':part['id'],
              'old':current[part['category']]['name'],'new':part['name'],
              'old_price':current[part['category']]['price'],'new_price':part['price']}
             for part in parts if part['id']!=current[part['category']]['id']]
    changes = [item for item in changed if item['category_id']!=category]
    adjustment={'category':category,'direction':direction,'keep_others':keep_others,'changes':changed,
                'retained_count':len(CATEGORIES)-len(changed),'extra_changes':len(changes),
                'old_total':before['total'],'new_total':pricing['total'],'price_difference':pricing['total']-before['total'],
                'old_budget':data['budget'],'budget':profile['budget'],'search_limited':exhausted,
                'old_price':old['price'],'new_price':target['price'],
                'metric_changes':{key:round(metrics[key]-before_metrics[key],1) for key in ('gaming','creator','overall')}}
    reason=f"定向调整{CATEGORIES[category]}：{old['name']} → {target['name']}；保留 {adjustment['retained_count']} 件原方案配件。"
    if changes:
        reason+='联动调整 '+ '、'.join(item['category'] for item in changes)+'。'
    preview={'old':old['name'],'new':target['name'],'ids':[part['id'] for part in parts],
             'pricing':pricing,'metrics':metrics,'compatibility':report,'new_total':pricing['total'],
             'purchase_budget':available,'cost_change':adjustment['price_difference']}
    saved_id,snapshot=_save_preview(session_id,build_id,strategy,category,data,profile,revision,lookup,preview,
                       '定向调整方案',reason,'已完成同类价格方向调整和整机兼容性复核。',adjustment)
    return {'build_id':saved_id,'budget':profile['budget'],'plans':snapshot['plans'],'adjustment':adjustment,
            'message':snapshot['message']}


def format_component_adjustment(result):
    if result.get('error'):
        return result['error']
    change=result['adjustment']
    target=next(item for item in change['changes'] if item['category_id']==change['category'])
    plan=result['plans'][0]
    lines=[f"已为你调整 **{target['category']}**：",
           f"- 原配件：{target['old']}（参考价 ¥{target['old_price']:,}）",
           f"- 新配件：**{target['new']}**（参考价 ¥{target['new_price']:,}）",
           f"- 单件价差：¥{target['new_price']-target['old_price']:+,}",
           f"- 整机新购支出：¥{change['old_total']:,} → **¥{change['new_total']:,}**（¥{change['price_difference']:+,}）",
           f"- 总预算 ¥{result['budget']:,}，预算剩余 ¥{plan['pricing']['remaining']:,}。",
           f"- **保留 {change['retained_count']} 件**原方案配件；兼容性：{plan['compatibility']['status']}。"]
    if metrics:=change.get('metric_changes'):
        lines.append(f"课堂相对指数变化：游戏 {metrics['gaming']:+.1f}，创作 {metrics['creator']:+.1f}，综合 {metrics['overall']:+.1f}。")
    extras=[item for item in change['changes'] if item['category_id']!=change['category']]
    if extras:
        lines.append('联动调整（预算与兼容性约束下）：'+'；'.join(f"{item['category']}：{item['old']} → {item['new']}" for item in extras)+'。')
    if change.get('search_limited'):
        lines.append('本次搜索达到候选数量上限，已保存其中通过检查的方案。')
    lines.append('新方案已保存，可以查看完整清单、前后对比和导出报告。')
    return '\n\n'.join(lines)
