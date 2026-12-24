"""老师 V3 会话记忆的持久化版本。服务端可跨进程读取。"""
from services.database import create_session, get_profile, history, save_profile


def get_session_history(session_id):
    return history(session_id)


def get_session_memory(session_id):
    return {'profile': get_profile(session_id), 'history': history(session_id)}
