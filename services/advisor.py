"""统一入口：负责会话落库、调用真实 Agent 或明确标记的本地演示。"""
from services import database
from stages.offline_demo import demo_reply


def answer(session_id, question, mode='agent', on_event=None):
    question = question.strip()
    if not question:
        raise ValueError('请输入问题')
    database.add_message(session_id, 'user', question)
    trace = []
    actual_mode = '真实 Agent' if mode == 'agent' else '本地规则演示'
    try:
        if mode == 'agent':
            from stages.v6_agent import agent_reply
            text = agent_reply(session_id, question, trace, on_event)
        else:
            text = demo_reply(session_id, question, trace, on_event)
    except Exception as exc:
        # 隐藏 API 响应中的凭据等敏感细节，同时保留可定位的异常类型。
        if mode == 'agent':
            generated = next((e['result'] for e in reversed(trace) if e['name'] == 'recommend_builds' and e['status'] == '成功'), None)
            if generated is not None:
                from stages.offline_demo import format_plan_summary
                actual_mode = 'Agent 中断 · 已完成工具结果'
                text = format_plan_summary(generated, database.get_profile(session_id))
            else:
                actual_mode = 'Agent 异常 · 本地规则降级'
                try:
                    text = demo_reply(session_id, question, trace, on_event, origin='本地规则降级', rag_mode='local')
                except Exception:
                    text = f'本次处理遇到 {type(exc).__name__}，请检查模型配置或重新尝试。'
        else:
            actual_mode = '本地处理异常'
            text = f'本次处理遇到 {type(exc).__name__}，请检查本地索引与数据。'
    trace.sort(key=lambda event: event.get('started_at', 0))
    database.add_message(session_id, 'assistant', text, trace, actual_mode)
    return text, trace, actual_mode
