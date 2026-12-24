"""统一入口：负责会话落库、调用真实 Agent 或明确标记的本地演示。"""
from services import database
from stages.offline_demo import demo_reply


def answer(session_id, question, mode='agent'):
    question = question.strip()
    if not question:
        raise ValueError('请输入问题')
    database.add_message(session_id, 'user', question)
    trace = []
    actual_mode = '真实 Agent' if mode == 'agent' else '本地规则演示'
    try:
        if mode == 'agent':
            from stages.v6_agent import agent_reply
            text = agent_reply(session_id, question, trace)
        else:
            text = demo_reply(session_id, question, trace)
    except Exception as exc:
        # 隐藏 API 响应中的凭据等敏感细节，同时保留可定位的异常类型。
        actual_mode = 'Agent 连接异常'
        text = f'本次处理遇到 {type(exc).__name__}。请检查模型配置或切换至本地规则演示模式，再重试此问题。'
    database.add_message(session_id, 'assistant', text, trace, actual_mode)
    return text, trace, actual_mode
