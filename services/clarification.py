"""Persist partial build intent and ask only for material missing information."""
import re

from services import database
from services.constraints import infer_constraints
from services.requirements import infer_patch
from services.hardware_compare import comparison_request
from stages.offline_demo import component_query, extract_budget, part_mentions, upgrade_request

QUESTIONS={'budget':'本次新购预算是多少元？','usage':'主要用来玩什么游戏、办公还是剪辑/建模？',
           'gpu':'已有显卡的具体型号是什么（例如 RTX 4060）？','cpu':'已有处理器的具体型号是什么？',
           'motherboard':'已有主板的具体型号是什么？','ram':'已有内存的容量及 DDR 类型是什么？',
           'ssd':'已有 SSD 的目录型号是什么？','psu':'已有电源的额定功率与型号是什么？',
           'case':'已有机箱的具体型号是什么？','cooler':'已有散热器的型号是什么？'}
CATEGORY_WORDS={'gpu':('显卡','gpu','rtx','rx','gtx'),'cpu':('cpu','处理器','ryzen','锐龙','i3','i5','i7','i9'),'motherboard':('主板',),'ram':('内存',),
                'ssd':('固态','SSD','ssd','硬盘'),'psu':('电源',),'case':('机箱',),'cooler':('散热器',)}
OWNERSHIP_DECLARATION = re.compile(r'已经有|已有|自带|我有一张|我有一颗|我有一块|我有一个|不用买|忘了说')
COMPLETED_REPLACEMENT = re.compile(r'更换成了|换成了|更换了|换了一|换了')
REMOVAL_WORDS = ('卖掉', '移除', '不再使用', '不再用', '去掉已有', '不保留', '不要保留', '不再保留')
CLEAR_OWNED = ('没有已有配件', '没有旧配件', '没有已有硬件', '清空已有配件')


def mentioned_categories(text):
    return {key for key, words in CATEGORY_WORDS.items() if any(word.lower() in text.lower() for word in words)}


def ownership_patch(question, profile, resolving=()):
    """Resolve explicit additions and removals against the existing inventory."""
    lookup = {p['id']: p for p in database.catalog(include_archived=True)}
    remembered = {lookup[i]['category']: i for i in profile['owned_ids'] if i in lookup}
    additions, removals = {}, set()
    if any(word in question for word in CLEAR_OWNED):
        removals.update(remembered.values())
    for clause in re.split(r'[。；;，,！？!?\n]', question):
        replacement = COMPLETED_REPLACEMENT.search(clause)
        if any(word in clause for word in REMOVAL_WORDS):
            parts = part_mentions(clause)
            if parts:
                removals.update(p['id'] for p in parts if p['id'] in remembered.values())
            else:
                removals.update(remembered[c] for c in mentioned_categories(clause) if c in remembered)
        elif replacement or OWNERSHIP_DECLARATION.search(clause):
            target = clause[replacement.end():] if replacement else clause
            for part in part_mentions(target):
                additions[part['category']] = part['id']
        elif resolving:
            for part in part_mentions(clause):
                if part['category'] in resolving:
                    additions[part['category']] = part['id']
    return {'owned_ids': list(additions.values()), 'remove_owned_ids': sorted(removals)}


def is_knowledge_question(question):
    question=question.strip()
    if question.startswith(('为什么','什么是','解释','原理','怎么判断','请解释','如何判断','怎么理解','什么叫')):
        return True
    wants_plan=any(x in question for x in ('推荐三套','推荐一套','帮我配','重新推荐','生成配置','生成方案'))
    return not wants_plan and '知识库' in question and any(x in question for x in ('解释','说明','检索','引用','查询','根据','为什么'))


def classify_request(question, pending=None):
    if is_knowledge_question(question): return 'knowledge'
    if comparison_request(question) or any(w in question for w in ('导出','下载','打印','对比','整机诊断','瓶颈')):
        return 'other'
    mentioned=part_mentions(question)
    if len(mentioned)>=2 and any(w in question for w in ('兼容','搭配','检查','能一起')):
        return 'other'
    if component_query(question): return 'other'
    if pending or COMPLETED_REPLACEMENT.search(question) or any(w in question for w in REMOVAL_WORDS) or any(w in question for w in ('装机','配电脑','配一台','配台','整机','配置','预算','升级','已有','已经有','自带','忘了说','重新推荐','想玩','主要玩','攒机','电脑推荐','配主机','电脑')) or extract_budget(question):
        return 'planning'
    return 'other'


def short_budget(question):
    value=extract_budget(question)
    if value: return value
    match=re.fullmatch(r'\s*(?:大概|约)?\s*(\d+(?:\.\d+)?)\s*([千万kK]?)\s*(?:元|块|左右|以内|上下)?[。！\s]*',question)
    if match:
        return int(float(match[1])*{'千':1000,'万':10000,'k':1000,'K':1000,'':1}[match[2]]) or None
    chinese=re.fullmatch(r'\s*([一二两三四五六七八九])([千万])\s*(?:元|块|左右|以内)?[。\s]*',question)
    if chinese:
        return ('一二三四五六七八九'.index(chinese[1].replace('两','二'))+1)*(1000 if chinese[2]=='千' else 10000)
    return None


def ownership_requirements(question, mentioned, profile):
    """Distinguish a new ownership declaration from retaining a remembered part."""
    recognized_categories = {p['category'] for p in mentioned}
    owned_ids = set(profile.get('owned_ids', []))
    known_categories = {p['category'] for p in database.catalog(include_archived=True) if p['id'] in owned_ids} if owned_ids else set()
    missing, retained = set(), set()
    for clause in re.split(r'[。；;，,！？!?\n]', question):
        if any(word in clause for word in REMOVAL_WORDS):
            continue
        replacement = COMPLETED_REPLACEMENT.search(clause)
        if replacement:
            target = clause[replacement.end():]
            missing.update(mentioned_categories(clause) - {p['category'] for p in part_mentions(target)})
            continue
        declarations = OWNERSHIP_DECLARATION.findall(clause)
        if not declarations:
            continue
        categories = mentioned_categories(clause[OWNERSHIP_DECLARATION.search(clause).end():]) - recognized_categories
        keep_requested = re.search(r'保留(?!预算|金额|资金|余量)|继续(?:使用|用)|沿用|不(?:再|要)?(?:更换|换|变)|别换|保持(?:原样|不变|不动)', clause)
        new_or_removed = any(word in clause for word in ('新买', '新换', '新入手', '换了', '新显卡', '新配件', '新增', '另一张', '另一块', '换掉', '换成', '不保留', '不要保留', '不再保留', '不再使用', '卖掉', '移除', '去掉'))
        if keep_requested and not new_or_removed:
            retained.update(categories & known_categories)
            missing.update(categories - known_categories)
        else:
            missing.update(categories)
    return missing, retained - missing


def assess(session_id, question, profile):
    pending=database.clarification(session_id)
    if pending and any(word in question for word in ('取消咨询','取消装机','先不配了','暂时不配')):
        database.save_clarification(session_id,None)
        return {'waiting':False,'cancelled':True,'question':question,'missing':[],'reply':'已结束本次待补充的装机咨询。'}
    if classify_request(question,pending)!='planning':
        return {'waiting':False,'question':question,'missing':[],'bypassed':True}
    mentioned=part_mentions(question)
    patch=infer_patch(question)
    budget=short_budget(question) if pending else extract_budget(question)
    missing_parts, retained_parts = ownership_requirements(question, mentioned, profile)
    required=(set(pending.get('missing_owned',[])) if pending else set()) - (set(p['category'] for p in mentioned)|retained_parts)
    required |= missing_parts
    if any(word in question for word in ('没有已有配件','全新配件','没有旧配件','没有显卡','没有已有硬件')):
        required.clear()
    effective_budget=budget or profile['budget']
    has_usage=bool(profile.get('usage') or patch.get('workload'))
    missing=(['budget'] if not effective_budget else [])+(['usage'] if not has_usage else [])+sorted(required)
    if not missing and not pending and not retained_parts:
        return {'waiting':False,'question':question,'missing':[]}
    fields={'budget':budget,'usage':question[:160] if patch.get('workload') else None, **patch}
    fields.update(ownership_patch(question, profile, (pending or {}).get('missing_owned', [])))
    constraints=infer_constraints(question)
    if constraints: fields['constraints']=constraints
    upgrade=upgrade_request(question,profile,mentioned)
    if upgrade:
        fields.update(upgrade_mode=upgrade['enabled'],replaceable_ids=upgrade['replaceable_ids'])
        if upgrade['owned_ids']: fields['owned_ids']=upgrade['owned_ids']
    stored=database.save_profile(session_id,fields)
    if missing:
        database.save_clarification(session_id,{'missing':missing,'missing_owned':sorted(required),'original':(pending or {}).get('original',question)[:300]})
        lines=['还需要确认以下信息，补齐后将继续生成配置：']
        lines.extend(f'- {QUESTIONS[key]}' for key in missing)
        if stored['budget']: lines.append(f'已记录预算 ¥{stored["budget"]:,}。')
        if stored['usage']: lines.append('已记录用途与目标。')
        lines.append('也可补充显示器分辨率、具体游戏和已有配件。分辨率未明确时沿用画像中的参考目标。你可以只回复待确认的信息。')
        return {'waiting':True,'question':question,'missing':missing,'reply':'\n\n'.join(lines),'profile':stored}
    database.save_clarification(session_id,None)
    # All explicit fields are already in the durable profile. Avoid concatenating contradictory older requests.
    effective='根据当前已保存的预算、用途和装机约束，重新推荐三套配置。'
    if stored['upgrade_mode']: effective='根据当前已保存的旧机升级设置和预算，重新推荐三套升级方案。'
    return {'waiting':False,'question':effective,'missing':[],'resumed':bool(pending),'profile':stored}
