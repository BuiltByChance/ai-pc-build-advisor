"""V3.1 regression and end-to-end tests on an isolated runtime database."""
import os
import sys
import tempfile
import subprocess
from io import BytesIO


def verify():
    from services import database as db, configuration_editor as editor, catalog_admin
    from services.advisor import answer
    from services.factcheck import check_reply
    from services.monitor import summarize_runs
    from services.export_service import export_xlsx
    from openpyxl import load_workbook
    db.initialize(); sid=db.create_session('V3.1','v31-test')
    text,trace,mode=answer(sid,'我想配一台电脑','offline')
    assert mode=='需求澄清' and set(db.clarification(sid)['missing'])=={'budget','usage'} and not trace and not db.build_history(sid)
    text,trace,mode=answer(sid,'5000元','offline')
    assert mode=='需求澄清' and db.get_profile(sid)['budget']==5000 and db.clarification(sid)['missing']==['usage']
    # An unrelated knowledge question must not consume the open clarification, or generate a build.
    answer(sid,'为什么 DDR4 和 DDR5 内存不能混用？','offline')
    assert db.clarification(sid)['missing']==['usage'] and not db.build_history(sid)
    subprocess.run([sys.executable,'-c',"from services.database import clarification,get_profile; assert clarification('v31-test')['missing']==['usage']; assert get_profile('v31-test')['budget']==5000"],check=True)
    text,trace,mode=answer(sid,'主要玩CS2电竞，已经有一张RTX 4060显卡。','offline')
    assert mode=='本地规则演示',text
    assert db.clarification(sid) is None and db.get_profile(sid)['owned_ids']==['G04']
    assert len(db.build_history(sid)[0]['data']['plans'])==3
    text,_,mode=answer(sid,'我已有一张显卡了，重新推荐。','offline')
    assert mode=='需求澄清' and 'gpu' in db.clarification(sid)['missing']
    text,trace,mode=answer(sid,'RTX 4060','offline'); assert mode=='本地规则演示' and db.clarification(sid) is None
    print('通过：预算/用途澄清、多轮补充、待确认状态跨进程持久化、已有配件型号澄清',flush=True)
    doc={'source':'测试知识.md','section':'内存','citation':'01-01-01','content':'DDR5 32GB 内存与主板类型应匹配。'}
    bad='RTX 9999 售价¥1，功耗9999W，游戏250FPS，引用[99-99-99]。'
    out,audit,status=check_reply(bad,'请解释知识库内存规则',[],[doc],db.get_profile(sid))
    assert audit['corrected'] and 'RTX 9999' not in out and '250FPS' not in out and '01-01-01' in out and len(audit['issues'])>=3
    good,audit,_=check_reply('DDR5 32GB 内存应与主板类型匹配。[01-01-01]','请解释知识库内存规则',[],[doc],db.get_profile(sid))
    assert not audit['corrected'] and '32GB' in good
    _,audit,_=check_reply('DDR4 和 DDR5 可以混用。[01-01-01]','解释内存兼容性',[],[doc],db.get_profile(sid)); assert audit['corrected']
    out,audit,_=check_reply('报价只有¥1且保证兼容。','重新推荐配置',trace,[],db.get_profile(sid),'passed')
    assert audit['corrected'] and audit['method']=='结构化推荐结果对齐' and '报价只有¥1' not in out
    assert any(e['name']=='fact_check' for e in db.history(sid)[-1]['workflow'])
    print('通过：虚构型号、数值、帧率和引用拦截，工具价格与兼容结果对齐',flush=True)
    build=db.build_history(sid)[0]; strategy=build['data']['plans'][0]['strategy']; count=len(db.build_history(sid))
    alternatives=editor.replacements(sid,build['id'],strategy,'gpu'); assert not any(r['feasible'] for r in alternatives['candidates'])
    alternatives=editor.replacements(sid,build['id'],strategy,'ram'); feasible=[r for r in alternatives['candidates'] if r['feasible']]
    if not feasible:
        alternatives=editor.replacements(sid,build['id'],strategy,'ssd'); feasible=[r for r in alternatives['candidates'] if r['feasible']]
    if not feasible:
        alternatives=editor.replacements(sid,build['id'],strategy,'case'); feasible=[r for r in alternatives['candidates'] if r['feasible']]
    assert feasible and len(db.build_history(sid))==count
    row=feasible[0]; category=alternatives['category']
    new_id,snapshot=editor.confirm_replacement(sid,build['id'],strategy,category,row['new_id'],alternatives['revision'],row['new_total'])
    assert len(db.build_history(sid))==count+1 and 'G04' in snapshot['plans'][0]['ids'] and snapshot['plans'][0]['pricing']['total']==row['new_total']
    assert snapshot['plans'][0]['compatibility']['status']=='基础规则通过' and len(snapshot['plans'])==1
    assert sum(i['cost'] for i in snapshot['plans'][0]['pricing']['items'])==row['new_total']
    book=load_workbook(BytesIO(export_xlsx(snapshot))); assert book['装机方案总览']['B6'].value==row['new_total']
    text,trace,mode=answer(sid,'导出全部方案 PDF','offline'); assert any(e['name']=='export_build' and e['status']=='成功' for e in trace)
    latest=db.build_history(sid)[0]; alternative=editor.replacements(sid,latest['id'],strategy,category); feasible=[r for r in alternative['candidates'] if r['feasible']]
    assert feasible
    candidate=feasible[0]; current={p['id']:p for p in db.catalog()}[candidate['new_id']]
    catalog_admin.apply_rows([{'id':candidate['new_id'],'price':current['price']+1,'source':'事务测试价格','observed_on':'2026-12-24'}])
    try: editor.confirm_replacement(sid,latest['id'],strategy,category,candidate['new_id'],alternative['revision'],candidate['new_total'])
    except ValueError as error: assert '目录' in str(error)
    else: raise AssertionError('stale price preview was saved')
    assert len(db.build_history(sid))==count+1
    print('通过：同类配件预览、锁定硬约束、确认后保存、Excel/PDF 导出和过期价格拦截',flush=True)
    summary=summarize_runs(db.monitor_runs(sid)); assert summary['turns']>=6 and summary['model_calls']==0 and summary['recorded_turns']==summary['turns'] and summary['tools']>0 and summary['avg_wall_ms'] is not None
    print('通过：本地模式无伪造模型用量、工作流与工具指标持久化',flush=True)


if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='pc-advisor-v31-test-') as directory:
        env=os.environ|{'PC_ADVISOR_BASELINE_CATALOG':'1', 'PC_ADVISOR_RUNTIME':directory,'EMBEDDING_MODE':'local'}
        subprocess.run([sys.executable,'-c','from scripts.v31_test import verify; verify()'],env=env,check=True)
