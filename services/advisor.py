"""Unified entry point: persist conversation and run the V3 LangGraph workflow."""
from services import database
from services.workflow import run_workflow


def answer(session_id, question, mode='agent', on_event=None, on_workflow=None, selected_strategy=None):
    question=question.strip()
    if not question:
        raise ValueError('请输入问题')
    with database.session_lock(session_id):
        database.get_profile(session_id)
        database.add_message(session_id,'user',question)
        text,trace,actual,workflow,telemetry=run_workflow(session_id,question,mode,on_event,on_workflow,selected_strategy)
        database.add_message(session_id,'assistant',text,trace,actual,workflow,telemetry)
        return text,trace,actual
