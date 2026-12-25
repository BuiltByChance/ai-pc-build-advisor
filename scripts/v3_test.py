"""V3 integration: actual StateGraph, diagnosis, catalog transactions and managed RAG."""
import json
import os
import subprocess
import sys
import tempfile
from io import BytesIO
from unittest.mock import patch


def verify():
    from openpyxl import load_workbook, Workbook
    from reportlab.pdfgen.canvas import Canvas
    from services import database as db, catalog_admin, knowledge_admin, rag_service
    from services.advisor import answer
    from services.diagnosis import diagnose_build
    from services.hardware_service import calculate_price
    from services.rag_evaluation import evaluate_rag
    from rag.build_kb_index import load_chunks

    db.initialize()
    old=['C02','M02','G03','R01','S02','P03','K02','H01']; unlocked=['C02','G03','R01']
    sid=db.create_session('V3 测试','v3-test')
    db.save_profile(sid,{'owned_ids':old,'budget':2000,'usage':'2K游戏','upgrade_mode':True,'replaceable_ids':unlocked})
    events=[]; text,trace,actual=answer(sid,'根据现有旧机和2000元预算重新推荐三套升级方案。','offline',on_workflow=events.append)
    assert actual=='本地规则演示',text
    wf=db.history(sid)[-1]['workflow']; assert [r['name'] for r in wf]==['read_memory','route_request','clarify','retrieve','agent','verify','fact_check','finish']
    verification=next(r for r in wf if r['name']=='verify'); assert verification['status']=='成功' and all(p['passed'] for p in verification['detail']['plans'])
    assert len(events)==len(wf)*2 and {e['phase'] for e in events}=={'start','finish'}
    saved=db.build_history(sid)[0]['data']; assert len(saved['plans'])==3
    # Force a one-time discrepancy at the graph boundary, then verify actual recomputation and conditional edge.
    calls=0
    def discrepancy(*args,**kwargs):
        nonlocal calls
        calls+=1
        result=calculate_price(*args,**kwargs)
        return result|{'total':result['total']+1} if calls==1 else result
    with patch('services.workflow.calculate_price',side_effect=discrepancy):
        answer(sid,'重新推荐三套升级配置。','offline')
    retry=db.history(sid)[-1]['workflow']; names=[r['name'] for r in retry]
    assert names.count('verify')==2 and names.count('retry')==1 and next(r for r in reversed(retry) if r['name']=='verify')['status']=='成功'
    print('通过：LangGraph 实际节点、事件持久化、校验失败的条件重算与再次验证',flush=True)
    report=diagnose_build(old,db.get_profile(sid)['demand'],2000,unlocked)
    assert not report['missing'] and len(report['upgrades'])==3
    assert all(row['new_cost']<=2000 and row['compatibility']=='基础规则通过' for row in report['upgrades'])
    assert all(c['old_id'] in unlocked for row in report['upgrades'] for c in row['changes'])
    assert diagnose_build(['C02','G03'])['missing'] and diagnose_build(['C02','M05'])['compatibility']['status']=='不兼容'
    text,trace,actual=answer(sid,'诊断我的电脑瓶颈和升级路径。','offline')
    assert actual=='LangGraph 规则诊断' and any(e['name']=='diagnose_pc' and e['status']=='成功' for e in trace)
    assert [r['name'] for r in db.history(sid)[-1]['workflow']]==['read_memory','route_request','retrieve','diagnosis','verify','fact_check','finish']
    print('通过：完整/缺失/冲突配置诊断，预算升级路径、LangGraph 诊断分支和真实工具',flush=True)
    original={p['id']:p for p in db.catalog()}; before=original['G11']['price']
    result=catalog_admin.apply_rows([{'id':'G11','price':before-100,'source':'V3 测试参考表','observed_on':'2026-12-24'}]); assert result['updated']==1
    db.initialize(); current={p['id']:p for p in db.catalog()}; assert current['G11']['price']==before-100
    assert catalog_admin.price_history('G11')[0]['price']==before-100 and len(catalog_admin.price_history('G11'))==2
    assert saved['plans'][0]['pricing']['total']==before and db.build_history(sid)[-1]['data']['plans'][0]['pricing']['total']==before
    # Add new compatible GPU through actual XLSX import.
    wb=Workbook(); sheet=wb.active; sheet.title='硬件目录'; sheet.append(catalog_admin.FIELDS)
    row=original['G04']|{'id':'G99','name':'V3 测试显卡 SKU','price':1000,'source':'测试目录','observed_on':'2026-12-24'}
    sheet.append([row.get(key) for key in catalog_admin.FIELDS]); content=BytesIO(); wb.save(content)
    assert catalog_admin.apply_rows(catalog_admin.read_xlsx(content.getvalue()))['new']==1
    template=catalog_admin.read_xlsx(catalog_admin.template_xlsx()); assert len(template)==76
    assert catalog_admin.apply_rows(template)['unchanged']==76
    revision=db.revision('catalog')
    try:
        catalog_admin.apply_rows([{'id':'G11','price':1,'source':'rollback','observed_on':'2026-12-24'}, {'id':'G12','price':-1,'source':'invalid','observed_on':'2026-12-24'}])
    except ValueError: pass
    else: raise AssertionError('invalid batch accepted')
    assert db.revision('catalog')==revision and catalog_admin.price_history('G11')[0]['price']==before-100
    text,trace,mode=answer(sid,'重新推荐三套升级方案。','offline')
    assert db.build_history(sid)[0]['data']['catalog_revision']==revision
    print('通过：价格持久化与历史快照、真实 Excel 新型号导入、批量失败回滚、推荐使用新目录',flush=True)
    assert len(load_chunks())==93
    phrase='星轨晶格调试模块 SVX948 测试知识。'
    code=knowledge_admin.upload_document('v3-test.md',('# 特殊测试\n## 星轨晶格\n'+phrase).encode())
    assert any(d.metadata['citation'].startswith(code) for d in load_chunks())
    assert any(d['citation'].startswith(code) for d in rag_service.retrieve_hardware_knowledge(phrase,'local'))
    knowledge_admin.update_document(code,'# 更新\n## 量子镜面\n量子镜面调参协议 ZD551 新知识。',True)
    assert any(d['citation'].startswith(code) and 'ZD551' in d['content'] for d in rag_service.retrieve_hardware_knowledge('量子镜面 ZD551','local'))
    knowledge_admin.update_document(code,'# 更新\n## 量子镜面\n量子镜面调参协议 ZD551 新知识。',False)
    assert not any(d['citation'].startswith(code) for d in rag_service.retrieve_hardware_knowledge('量子镜面 ZD551','local'))
    knowledge_admin.remove_document(code)
    pdf=BytesIO(); canvas=Canvas(pdf); canvas.drawString(50,700,'PC V3 test guide ZZZ793 GPU memory'); canvas.save()
    pdf_id=knowledge_admin.upload_document('gpu-guide.pdf',pdf.getvalue()); assert any(d['id']==pdf_id for d in knowledge_admin.documents())
    knowledge_admin.remove_document(pdf_id)
    txt_id=knowledge_admin.upload_document('extra.txt',b'PC advisor extra guidance: memory capacity'); knowledge_admin.remove_document(txt_id)
    assert len(load_chunks())==93 and len(knowledge_admin.documents())==31
    metrics=evaluate_rag('local'); assert metrics['revision']==db.revision('knowledge') and metrics['questions']==60
    print('通过：Markdown/TXT/PDF 导入、编辑/停用/删除、同进程索引刷新及真实 RAG 评估',flush=True)
    script='''from services import database as d
from services import catalog_admin
assert d.get_profile('v3-test')['budget']==2000
assert d.history('v3-test')[-1]['workflow'][-1]['name']=='finish'
assert len(d.catalog())==76
assert len(catalog_admin.price_history('G11'))==2'''
    subprocess.run([sys.executable,'-c',script],check=True)
    print('通过：跨进程持久化工作流、目录价格与知识修订',flush=True)


if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='pc-advisor-v3-test-') as directory:
        env=os.environ|{'PC_ADVISOR_BASELINE_CATALOG':'1', 'PC_ADVISOR_RUNTIME':directory,'EMBEDDING_MODE':'local'}
        subprocess.run([sys.executable,'-c','from scripts.v3_test import verify; verify()'],env=env,check=True)
