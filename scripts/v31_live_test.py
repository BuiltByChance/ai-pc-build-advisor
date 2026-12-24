"""Actual V3.1 agent callbacks and knowledge-only route in a disposable database."""
import os, sys, tempfile, subprocess


def verify():
    from services import database as db, knowledge_admin
    from services.advisor import answer
    from services.monitor import summarize_runs
    db.initialize(); sid=db.create_session('真实 V3.1 测试','live-v31')
    text,trace,mode=answer(sid,'我想配一台电脑。','agent')
    assert mode=='需求澄清' and not trace and db.history(sid)[-1]['telemetry']['model_calls']==[]
    text,trace,mode=answer(sid,'预算5000元，主要玩2K游戏，偶尔剪视频。','agent')
    assert mode=='真实 Agent',text
    assert len(db.build_history(sid)[0]['data']['plans'])==3
    run=db.history(sid)[-1]; calls=run['telemetry']['model_calls']; assert calls and all(c['status']=='成功' for c in calls),calls
    assert all(c['ms']>=0 for c in calls) and any(c['total_tokens'] is not None for c in calls),calls
    print('实际 qwen-plus 模型调用',len(calls),'次，实际 Token',sum(c['total_tokens'] or 0 for c in calls),flush=True)
    doc_id=knowledge_admin.upload_document('v31-测试知识.md','## 检索标记 CVX793\n装机复核时检查 CPU 插槽、电源容量和内存类型。'.encode())
    before=len(db.build_history(sid)); text,trace,mode=answer(sid,'请根据知识库检索 CVX793，说明装机复核时的三项检查，并引用编号。','agent')
    assert mode=='真实 Agent',text
    assert len(db.build_history(sid))==before and doc_id in text,text
    assert any(e['name']=='search_hardware_knowledge' and e['status']=='成功' for e in trace)
    wf=db.history(sid)[-1]['workflow']; assert next(n for n in wf if n['name']=='fact_check')['status']=='成功'
    result=summarize_runs(db.monitor_runs(sid)); assert result['model_calls']>=len(calls) and result['total_tokens']>0
    print('通过：真实多轮 Agent、模型 Callback Token、动态 RAG 知识问答无额外推荐、事实校验及监控聚合',flush=True)

if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='pc-advisor-v31-live-') as directory:
        subprocess.run([sys.executable,'-c','from scripts.v31_live_test import verify; verify()'],env=os.environ|{'PC_ADVISOR_RUNTIME':directory,'EMBEDDING_MODE':'dashscope'},check=True)
