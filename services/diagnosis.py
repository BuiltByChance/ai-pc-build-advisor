"""Explainable PC diagnosis using reference indices, goal targets and compatibility rules."""
from config.constants import CATEGORIES
from services.hardware_service import resolve_parts, check_parts, power_requirement, recommend_builds
from services.recommendation import baseline_report
from services.requirements import demand_profile, targets


def diagnose_build(ids, demand=None, budget=None, replaceable_ids=None, constraints=None):
    parts=resolve_parts(ids)
    demand=demand_profile('',demand)
    goal=targets(demand)
    baseline=baseline_report(parts,goal,demand['workload'])
    by={p['category']:p for p in parts}
    findings=[]
    def finding(category,level,detail,action,severity):
        findings.append({'category':category,'level':level,'detail':detail,'action':action,'severity':severity})
    for check in baseline['compatibility']['checks']:
        if check['status']=='不通过':
            finding(check['rule'],'兼容冲突',check['detail'],'先解决基础兼容性问题，再评估性能升级。',100)
    if 'cpu' in by and 'gpu' in by:
        cpu,gpu=by['cpu'],by['gpu']; expected=gpu['game']*goal['cpu_gpu_ratio']
        ratio=cpu['game']/max(1,expected)
        if ratio<.8:
            finding('CPU / GPU 匹配','CPU 相对偏弱',f"CPU 游戏指数 {cpu['game']}，按当前目标与 GPU 匹配的参考指数 {expected:.1f}。",'高刷及 CPU 密集场景可优先评估 CPU 升级。',min(80,round((1-ratio)*100)))
        elif ratio>1.25:
            finding('CPU / GPU 匹配','GPU 相对偏弱',f"CPU 游戏指数 {cpu['game']}，GPU 参考匹配所需 CPU 指数 {expected:.1f}。",'高分辨率和高画质游戏可优先评估显卡升级。',min(80,round((1-1/ratio)*100)))
        else:
            finding('CPU / GPU 匹配','相对均衡',f'CPU/GPU 目标匹配比 {ratio:.2f}，位于课堂模型参考范围 0.80–1.25。','结合具体游戏和应用实测复核。',0)
    for category,target,label in [('ram',goal['ram_target'],'内存'),('ssd',goal['storage_target'],'SSD')]:
        if category in by:
            current=by[category]['capacity']
            missing=current<target
            finding(label,'容量不足' if missing else '满足目标',f'登记容量 {current} GB，当前用途参考目标 {target} GB。',
                    '可优先评估容量升级。' if missing else '当前容量满足课程模型目标。',round(max(0,1-current/target)*75))
    if all(category in by for category in ('cpu','gpu','psu')):
        needed=power_requirement(by['cpu'],by['gpu']); spare=by['psu']['watts']-needed
        finding('电源余量','不足' if spare<0 else '余量较小' if spare<100 else '余量充足',
                f"额定 {by['psu']['watts']} W，课堂规则建议至少 {needed} W，余量 {spare:+d} W。",'升级显卡时重新检查供电接头和厂商电源要求。',90 if spare<0 else 25 if spare<100 else 0)
    if baseline['metrics'] and demand['workload']!='office':
        score=baseline['metrics']['gaming']; target=goal['gaming_target']
        finding('目标性能','低于相对目标' if score<target else '达到相对目标',f'游戏相对指数 {score:.1f} / 目标 {target}。',
                '结合预算评估升级路径。' if score<target else '按需求选择是否升级。',round(max(0,1-score/target)*70))
    findings.sort(key=lambda row: -row['severity'])
    upgrades=[]; upgrade_message='未指定升级预算。'
    if budget:
        if baseline['missing']:
            upgrade_message='登记完整配件后可计算升级路径。'
        else:
            allowed=list(replaceable_ids) if replaceable_ids is not None else [p['id'] for p in parts if p['category'] in ('cpu','gpu','ram','ssd')]
            data=recommend_builds(budget,ids,'',demand,constraints,True,allowed)
            upgrades=[{'title':p['title'],'new_cost':p['pricing']['total'],'remaining':p['pricing']['remaining'],
                       'changes':[c for c in p['changes'] if c['status']=='更换'],'gains':p['gains'],
                       'compatibility':p['compatibility']['status']} for p in data['plans']]
            upgrade_message=data['message']
    return {'parts':baseline['parts'],'missing':baseline['missing'],'metrics':baseline['metrics'],'target':goal,
            'compatibility':baseline['compatibility'],'findings':findings,'upgrades':upgrades,'upgrade_message':upgrade_message,
            'budget':budget,'demand':demand,'note':'基于目录课堂相对指数及显式规则的匹配诊断，不能解释为真实帧率或硬件利用率百分比。实际表现取决于游戏、画质、温度和驱动。'}


def format_diagnosis(report, sources=None):
    lines=['### 整机瓶颈与升级诊断',f"基础兼容性：**{report['compatibility']['status']}**。"]
    if report['missing']:
        lines.append('还需登记：'+'、'.join(report['missing'])+'。目前只能分析已知配件。')
    for finding in report['findings']:
        lines.append(f"- **{finding['category']} · {finding['level']}**：{finding['detail']} {finding['action']}")
    if report['upgrades']:
        lines.append('**预算内升级路径**')
        for row in report['upgrades']:
            changes='、'.join(c['new_name'] for c in row['changes'])
            lines.append(f"- {row['title']}：¥{row['new_cost']:,}，{changes}，游戏指数 {row['gains']['gaming']:+.1f}，创作指数 {row['gains']['creator']:+.1f}。")
    elif report['budget']:
        lines.append(report['upgrade_message'])
    if sources:
        lines.append('知识依据：'+'；'.join(f"{d['source']} [{d['citation']}]" for d in sources[:3]))
    lines.append(report['note'])
    return '\n\n'.join(lines)
