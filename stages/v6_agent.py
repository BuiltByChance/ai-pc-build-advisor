"""老师 V6 的改造：create_agent + tools + SQLite 持久化检查点。"""
import json

from langchain.agents import create_agent
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.sqlite import SqliteSaver

from config.constants import SYSTEM_PROMPT
from config.llm_factory import get_chat_model
from config.settings import CHECKPOINT_DB
from services import database
from tools.hardware_tools import make_tools
from stages.offline_demo import part_mentions, extract_budget, component_query, demo_reply, format_plan_summary


def build_v6_agent(session_id, trace, checkpointer):
    return create_agent(get_chat_model(), make_tools(session_id, trace),
                        system_prompt=SYSTEM_PROMPT, checkpointer=checkpointer)


def agent_reply(session_id, question, trace):
    profile = database.get_profile(session_id)
    recent = database.history(session_id)[-13:-1]
    context = ('服务端持久化画像：' + json.dumps(profile, ensure_ascii=False)
               + '\n近期可见对话：' + json.dumps([{'role': m['role'], 'content': m['content']} for m in recent], ensure_ascii=False))
    with SqliteSaver.from_conn_string(str(CHECKPOINT_DB)) as checkpointer:
        agent = build_v6_agent(session_id, trace, checkpointer)
        result = agent.invoke({'messages': [HumanMessage(content=context + '\n\n当前用户问题：' + question)]},
                              config={'configurable': {'thread_id': session_id}, 'recursion_limit': 26})
        message = result['messages'][-1]
        content = message.content
        if isinstance(content, list):
            content = '\n'.join(block.get('text', '') if isinstance(block, dict) else str(block) for block in content)
        if not content.strip():
            raise RuntimeError('模型未返回有效文本')
        # 对可确定的业务请求，如果模型漏掉必要工具，则使用业务规则补齐。
        # 补齐记录显式标注来源，以便答辩时区分 Agent 自选与服务端保障。
        successful = {e['name'] for e in trace if e['status'] == '成功'}
        mentions = part_mentions(question)
        needs_check = (len(mentions) >= 2 and any(word in question for word in ('兼容', '搭配', '检查', '能一起')))
        new_budget = extract_budget(question)
        needs_build = bool(new_budget and not component_query(question) and any(word in question for word in ('推荐', '装机', '配置', '预算', '游戏')))
        owns_part = bool(mentions and any(word in question for word in ('已有', '已经有', '自带', '忘了说')))
        current_profile = database.get_profile(session_id)
        needs_rebuild = ((needs_build and (current_profile['budget'] != new_budget or 'recommend_builds' not in successful))
                         or (owns_part and current_profile['budget'] and 'recommend_builds' not in successful))
        needs_export = any(word in question for word in ('导出', '下载')) and 'export_build' not in successful
        if (needs_check and 'check_compatibility' not in successful) or needs_rebuild or needs_export:
            before = len(trace)
            verified = demo_reply(session_id, question, trace)
            for event in trace[before:]:
                event['origin'] = '服务端业务保障'
            content = verified
        # Agent 已选出方案但省略显式复核时，服务端仍执行同一工具并标注来源。
        generated = next((e for e in reversed(trace) if e['name'] == 'recommend_builds' and e['status'] == '成功'), None)
        if generated and generated['result'].get('plans'):
            first_ids = generated['result']['plans'][0]['ids']
            tools_by_name = {t.name: t for t in make_tools(session_id, trace)}
            if not any(e['name'] == 'search_hardware_knowledge' and e['status'] == '成功' for e in trace):
                tools_by_name['search_hardware_knowledge'].invoke({'question': '已购配件 预算 游戏 剪辑 兼容性 ' + question})
                trace[-1]['origin'] = '服务端复核'
            for name in ('calculate_price', 'check_compatibility'):
                if not any(e['name'] == name and e['args'].get('ids') == first_ids and e['status'] == '成功' for e in trace):
                    tools_by_name[name].invoke({'ids': first_ids})
                    trace[-1]['origin'] = '服务端复核'
            # 让网页和回复的金额、兼容性状态始终来自同一工具结果，避免模型复述时出现偏差。
            content = format_plan_summary(generated['result'], database.get_profile(session_id))
        return content
