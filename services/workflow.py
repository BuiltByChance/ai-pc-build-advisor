"""LangGraph orchestrates persisted context, retrieval, agent/diagnosis, verification and a bounded retry."""
import json
from time import perf_counter
from typing import TypedDict, NotRequired
from uuid import uuid4

from langgraph.graph import StateGraph, START, END
from services import database, rag_service
from services.hardware_service import calculate_price, check_compatibility
from services.constraints import meets_constraint
from services.requirements import infer_patch
from stages.offline_demo import demo_reply, extract_budget, part_mentions, format_plan_summary
from tools.hardware_tools import make_tools
from services.clarification import assess, is_knowledge_question
from services.factcheck import check_reply
from services.monitor import ModelUsageRecorder

NODE_NAMES = {'read_memory':'读取持久化画像','route_request':'识别任务与分支','retrieve':'RAG 知识检索',
              'agent':'Agent / 工具编排','diagnosis':'整机诊断工具','verify':'逐方案校验',
              'retry':'条件重算配置','clarify':'需求澄清','fact_check':'事实与引用校验','finish':'生成最终回复'}


class AdvisorState(TypedDict):
    session_id: str
    question: str
    mode: str
    profile: NotRequired[dict]
    route: NotRequired[str]
    sources: NotRequired[list]
    text: NotRequired[str]
    actual_mode: NotRequired[str]
    verification: NotRequired[str]
    attempts: NotRequired[int]
    waiting: NotRequired[bool]


def run_workflow(session_id, question, mode, on_event=None, on_workflow=None):
    trace, workflow = [], []
    start=perf_counter(); usage_recorder=ModelUsageRecorder()

    def tracked(name, node):
        def execute(state):
            start=perf_counter()
            event={'id':uuid4().hex[:10],'name':name,'label':NODE_NAMES[name],'status':'运行中'}
            if on_workflow:
                on_workflow(event | {'phase':'start'})
            try:
                updates, detail, status = node(state)
            except Exception as error:
                event.update(status='失败',detail=f'{type(error).__name__}',ms=round((perf_counter()-start)*1000))
                workflow.append(event)
                if on_workflow:
                    on_workflow(event | {'phase':'finish'})
                raise
            event.update(status=status,detail=detail,ms=round((perf_counter()-start)*1000))
            workflow.append(event)
            if on_workflow:
                on_workflow(event | {'phase':'finish'})
            return updates
        return execute

    def read_memory(state):
        profile=database.get_profile(state['session_id'])
        return {'profile':profile}, {'budget':profile['budget'],'owned_ids':profile['owned_ids'],'demand':profile['demand']}, '成功'

    def route_request(state):
        question=state['question']
        if is_knowledge_question(question):
            route='grounded'
        elif any(word in question for word in ('瓶颈','整机诊断','诊断电脑','诊断配置','诊断我的','诊断一下','诊断上次','诊断当前')):
            route='diagnosis'
        elif any(word in question for word in ('导出','下载','打印','对比')):
            route='direct'
        else:
            route='grounded'
        return {'route':route}, {'route':route,'question':question}, '成功'

    def clarify(state):
        result=assess(session_id,state['question'],state['profile'])
        waiting=result['waiting'] or result.get('cancelled',False)
        detail={'missing':result['missing'],'resumed':result.get('resumed',False),'waiting':waiting}
        if waiting:
            return {'waiting':True,'text':result['reply'],'actual_mode':'需求澄清','profile':result.get('profile',state['profile'])},detail,'待确认' if result['waiting'] else '成功'
        return {'waiting':False,'question':result['question'],'profile':result.get('profile',state['profile'])},detail,'跳过' if result.get('bypassed') else '成功'

    def retrieve(state):
        try:
            query=f"{state['question']} {state['profile']['usage']} {state['profile']['demand']['resolution']}"
            sources=rag_service.retrieve_hardware_knowledge(query,'local' if state['mode']=='offline' else None)
            return {'sources':sources}, {'embedding':sources[0]['embedding'] if sources else '无结果',
                  'citations':[d['citation'] for d in sources],'fallback':bool(sources and sources[0].get('fallback'))}, '成功'
        except Exception as error:
            return {'sources':[]}, {'error':type(error).__name__}, '失败'

    def agent(state):
        question=state['question']
        actual='真实 Agent' if state['mode']=='agent' else '本地规则演示'
        try:
            if state['mode']=='agent':
                from stages.v6_agent import agent_reply
                text=agent_reply(session_id,question,trace,on_event,grounding=state.get('sources'),usage_recorder=usage_recorder)
            else:
                text=demo_reply(session_id,question,trace,on_event)
        except Exception as error:
            generated=next((e['result'] for e in reversed(trace) if e['name']=='recommend_builds' and e['status']=='成功'),None)
            if state['mode']=='agent' and generated is not None:
                actual='Agent 中断 · 已完成工具结果'
                text=format_plan_summary(generated,database.get_profile(session_id))
            elif state['mode']=='agent':
                actual='Agent 异常 · 本地规则降级'
                try:
                    text=demo_reply(session_id,question,trace,on_event,origin='本地规则降级',rag_mode='local')
                except Exception:
                    text=f'本次处理遇到 {type(error).__name__}，请检查模型配置或重新尝试。'
            else:
                actual='本地处理异常'; text=f'本次处理遇到 {type(error).__name__}，请检查本地索引与数据。'
        return {'text':text,'actual_mode':actual}, {'mode':actual,'tools':[e['name'] for e in trace]}, '成功' if actual in ('真实 Agent','本地规则演示') else '降级'

    def diagnosis(state):
        from services.diagnosis import format_diagnosis
        profile=state['profile']; mentioned=part_mentions(question); builds=database.build_history(session_id)
        use_plan=any(word in question for word in ('上次','推荐方案','当前方案','最新方案'))
        ids=profile['owned_ids']
        if use_plan and builds and builds[0]['data']['plans']:
            ids=builds[0]['data']['plans'][0]['ids']
        if mentioned:
            chosen={p['category']:p['id'] for p in database.catalog() if p['id'] in ids}
            chosen.update({p['category']:p['id'] for p in mentioned}); ids=list(chosen.values())
        elif not ids and builds and builds[0]['data']['plans']:
            ids=builds[0]['data']['plans'][0]['ids']
        patch=infer_patch(question)
        budget=extract_budget(question)
        if budget is None and profile['upgrade_mode'] and not use_plan:
            budget=profile['budget']
        allowed=profile['replaceable_ids'] if profile['upgrade_mode'] and set(ids)==set(profile['owned_ids']) else None
        tools={t.name:t for t in make_tools(session_id,trace,on_event=on_event,origin='LangGraph 诊断节点')}
        result=json.loads(tools['diagnose_pc'].invoke({'ids':ids,'budget':budget,'replaceable_ids':allowed,
                         'resolution':patch.get('resolution'),'workload':patch.get('workload')}))
        text=result.get('error') or format_diagnosis(result,state.get('sources'))
        return {'text':text,'actual_mode':'LangGraph 规则诊断'}, {'parts':len(ids),'findings':len(result.get('findings',[])),
                'paths':len(result.get('upgrades',[]))}, '失败' if result.get('error') else '成功'

    def verify(state):
        result=next((e['result'] for e in reversed(trace) if e['name']=='recommend_builds' and e['status']=='成功'),None)
        if not result or not result.get('plans'):
            return {'verification':'skip'}, {'reason':'当前任务未生成配置或无可行方案'}, '跳过'
        profile=database.get_profile(session_id)
        snapshot=next((b['data'] for b in database.build_history(session_id) if b['id']==result['build_id']),None)
        faults=[]; rows=[]
        if not snapshot or snapshot['budget']!=profile['budget'] or snapshot['constraints']!=profile['constraints'] or snapshot['demand']!=profile['demand'] or set(snapshot['owned_ids'])!=set(profile['owned_ids']) or snapshot['upgrade_mode']!=profile['upgrade_mode']:
            faults.append('推荐快照与当前画像不一致')
        elif snapshot['upgrade_mode'] and set(snapshot['replaceable_ids'])!=set(profile['replaceable_ids']):
            faults.append('允许替换的配件发生变化')
        else:
            if snapshot.get('catalog_revision', 0)!=database.revision('catalog'):
                faults.append('目录修订已变化')
            parts={p['id']:p for p in database.catalog()}
            locked=set(profile['owned_ids'])-set(profile['replaceable_ids'] if profile['upgrade_mode'] else [])
            for plan in snapshot['plans']:
                pricing=calculate_price(plan['ids'],profile['owned_ids'],profile['budget'])
                compatibility=check_compatibility(plan['ids'])
                same_prices=len(pricing['items'])==len(plan['pricing']['items']) and all(
                    a['id']==b['id'] and a['reference_price']==b['reference_price'] and a['cost']==b['cost']
                    for a,b in zip(pricing['items'],plan['pricing']['items']))
                constraints_ok=locked.issubset(plan['ids']) and all(meets_constraint(parts[i],profile['constraints']) for i in plan['ids'])
                passed=same_prices and constraints_ok and pricing['total']==plan['pricing']['total'] and pricing['total']<=snapshot['purchase_budget'] and compatibility['status']=='基础规则通过'
                rows.append({'name':plan['title'],'total':pricing['total'],'compatibility':compatibility['status'],'passed':passed})
                if not passed:
                    faults.append(plan['title']+' 金额或兼容性复核失败')
        return {'verification':'failed' if faults else 'passed'}, {'plans':rows,'issues':faults}, '失败' if faults else '成功'

    def retry(state):
        tools={t.name:t for t in make_tools(session_id,trace,on_event=on_event,origin='LangGraph 条件重算')}
        result=json.loads(tools['recommend_builds'].invoke({}))
        text=format_plan_summary(result,database.get_profile(session_id),state.get('sources'))
        return {'text':text,'attempts':1}, {'plans':len(result.get('plans',[])),'message':result.get('message') or result.get('error')}, '失败' if result.get('error') else '成功'

    def fact_check(state):
        text,detail,status=check_reply(state['text'],state['question'],trace,state.get('sources'),database.get_profile(session_id),state.get('verification'))
        return {'text':text},detail,status

    def finish(state):
        text=state['text']
        if state.get('verification')=='failed':
            text='当前画像或目录价格在计算过程中发生变化，推荐校验未通过。请重新生成方案。'
        return {'text':text}, {'mode':state['actual_mode'],'verification':state.get('verification'),'attempts':state.get('attempts',0)}, '成功'

    graph=StateGraph(AdvisorState)
    for name,fun in [('read_memory',read_memory),('route_request',route_request),('clarify',clarify),('retrieve',retrieve),('agent',agent),('diagnosis',diagnosis),('verify',verify),('retry',retry),('fact_check',fact_check),('finish',finish)]:
        graph.add_node(name,tracked(name,fun))
    graph.add_edge(START,'read_memory'); graph.add_edge('read_memory','route_request')
    graph.add_conditional_edges('route_request',lambda s:'agent' if s['route']=='direct' else 'retrieve' if s['route']=='diagnosis' else 'clarify',{'agent':'agent','retrieve':'retrieve','clarify':'clarify'})
    graph.add_conditional_edges('clarify',lambda s:'finish' if s['waiting'] else 'retrieve',{'finish':'finish','retrieve':'retrieve'})
    graph.add_conditional_edges('retrieve',lambda s:'diagnosis' if s['route']=='diagnosis' else 'agent',{'diagnosis':'diagnosis','agent':'agent'})
    graph.add_edge('agent','verify'); graph.add_edge('diagnosis','verify')
    graph.add_conditional_edges('verify',lambda s:'retry' if s['verification']=='failed' and not s.get('attempts') else 'fact_check',{'retry':'retry','fact_check':'fact_check'})
    graph.add_edge('retry','verify'); graph.add_edge('fact_check','finish'); graph.add_edge('finish',END)
    try:
        state=graph.compile().invoke({'session_id':session_id,'question':question,'mode':mode,'attempts':0},config={'recursion_limit':20})
        text,actual=state['text'],state['actual_mode']
    except Exception as error:
        text=f'工作流遇到 {type(error).__name__}，请检查已输入的配件或重试。'; actual='LangGraph 工作流异常'
    trace.sort(key=lambda event:event.get('started_at',0))
    telemetry={'wall_ms':round((perf_counter()-start)*1000),'model_calls':usage_recorder.calls()}
    return text,trace,actual,workflow,telemetry
