"""Interactive, preview-only replacement candidates, followed by explicit atomic confirmation."""
from copy import deepcopy
from config.constants import CATEGORIES
from services import database as db
from services.constraints import constraints_dict, meets_constraint, preference_bonus
from services.hardware_service import check_parts, quote_parts
from services.recommendation import baseline_report, core_metrics, metrics_for, plan_warnings, upgrade_index
from services.requirements import targets


def _context(session_id, build_id, strategy):
    history=db.build_history(session_id)
    if not history or history[0]['id']!=build_id:
        raise ValueError('请从当前会话的最新方案开始编辑。')
    data=history[0]['data']; profile=db.get_profile(session_id)
    plan=next((p for p in data['plans'] if p['strategy']==strategy),None)
    if not plan: raise ValueError('当前方案不存在。')
    keys=('budget','demand','constraints','owned_ids','upgrade_mode','replaceable_ids')
    for key in keys:
        actual=profile[key]; saved=data.get(key,[] if key=='replaceable_ids' else None)
        if key in ('owned_ids','replaceable_ids'):
            same=set(actual)==set(saved or [])
        else: same=actual==saved
        if not same: raise ValueError('当前用户画像已更新，请先重新生成配置，再编辑新方案。')
    revision=db.revision('catalog'); lookup={p['id']:p for p in db.catalog()}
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
    parts=[lookup[i] for i in preview['ids']]; goal=targets(data['demand']); owned=set(profile['owned_ids']); baseline=None
    changes=[]; gains={}
    if profile['upgrade_mode']:
        originals={lookup[i]['category']:lookup[i] for i in owned}
        baseline=baseline_report(list(originals.values()),goal,data['demand']['workload'])
        changes=[{'category':CATEGORIES[p['category']],'old_id':originals[p['category']]['id'],'old_name':originals[p['category']]['name'],
                  'new_id':p['id'],'new_name':p['name'],'status':'保留' if p['id'] in owned else '更换','cost':0 if p['id'] in owned else p['price']} for p in parts]
        gains={k:round(preview['metrics'][k]-baseline['metrics'][k],1) for k in ('gaming','creator','upgrade','overall')}
    plan={'strategy':strategy,'title':'交互式自定义方案','ids':preview['ids'],'pricing':preview['pricing'],'compatibility':preview['compatibility'],
          'score':preview['metrics']['overall'],'reason':f"用户确认替换：{preview['old']} → {preview['new']}。其余组件保持原方案。",
          'metrics':preview['metrics'],'warnings':plan_warnings(preview['metrics'],goal,data['demand']),'changes':changes,'gains':gains,
          'allocation':[{'category':p['category'],'name':CATEGORIES[p['category']],'cost':0 if p['id'] in owned else p['price'],
                         'share':round((0 if p['id'] in owned else p['price'])/max(preview['new_total'],1)*100,1)} for p in parts]}
    snapshot=deepcopy(data); snapshot.update(plans=[plan],catalog_revision=revision,purchase_budget=preview['purchase_budget'],baseline=baseline,
        message='用户明确确认后保存的兼容自定义方案。',search_stats={},minimum_budget=None,
        edit={'source_build':build_id,'source_strategy':strategy,'category':category,'old':preview['old'],'new':preview['new'],'cost_change':preview['cost_change']})
    expected={key:profile[key] for key in ('budget','demand','owned_ids','constraints','upgrade_mode','replaceable_ids')}
    saved_id=db.save_builds(session_id,snapshot,expected_revision=revision,source_build=build_id,expected_profile=expected)
    return saved_id,snapshot
