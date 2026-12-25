"""V2.1 集成测试：约束、升级、单品比较、RAG 评估及 PDF 实际数据。"""
import os
import subprocess
import sys
import tempfile
from io import BytesIO


def verify():
    from openpyxl import load_workbook
    from pypdf import PdfReader
    from services import database as db
    from services.advisor import answer
    from services.constraints import infer_constraints
    from services.hardware_compare import compare_hardware, comparison_request
    from services.hardware_service import recommend_builds
    from services.rag_evaluation import evaluate_rag
    from services.export_service import export_xlsx
    from services.pdf_report import export_pdf
    from stages.offline_demo import extract_budget

    db.initialize()
    parts = {p['id']: p for p in db.catalog()}
    assert len(parts) == 75
    query = '我有5000元预算，内存至少32GB，SSD至少1TB，预留500元，只用AMD CPU，优先NVIDIA显卡。'
    rules = infer_constraints(query)
    assert extract_budget(query) == 5000 and extract_budget('预留预算500元') is None
    assert rules['min_ram_gb'] == 32 and rules['min_ssd_gb'] == 1000 and rules['reserve'] == 500
    assert rules['cpu_brand'] == 'AMD' and rules['preferred_gpu_brand'] == 'NVIDIA'
    data = recommend_builds(5000, [], '游戏', constraints=rules | {'memory_type':'DDR5'})
    assert len(data['plans']) == 3
    for plan in data['plans']:
        assert plan['pricing']['total'] <= 4500
        assert plan['pricing']['remaining'] >= 500
        assert parts[plan['ids'][0]]['name'].startswith('AMD')
        assert parts[plan['ids'][3]]['capacity'] >= 32 and parts[plan['ids'][3]]['memory'] == 'DDR5'
        assert parts[plan['ids'][4]]['capacity'] >= 1000
    conflict = recommend_builds(5000, ['R01'], '游戏', constraints={'memory_type':'DDR5'})
    assert not conflict['plans'] and '锁定配件' in conflict['message']
    assert not recommend_builds(5000, [], '', constraints={'reserve':6000})['plans']
    print('通过：自然语言约束、品牌/DDR5、内存/SSD 容量、预留预算、锁定冲突')

    old = ['C02','M02','G03','R01','S02','P03','K02','H01']
    unlocked = ['C02','G03','R01']
    session = db.create_session('V2.1 升级测试', 'upgrade-test')
    db.save_profile(session, {'budget':2000, 'usage':'旧机升级，主要玩2K游戏', 'owned_ids':old,
                              'upgrade_mode':True,'replaceable_ids':unlocked})
    text, trace, mode = answer(session,'根据当前旧机升级设置和预算重新推荐三套方案。','offline')
    assert mode == '本地规则演示' and all(t['status']=='成功' for t in trace)
    saved = db.build_history(session)[0]['data']
    assert saved['upgrade_mode'] and saved['baseline']['complete'] and len(saved['plans']) == 3
    for plan in saved['plans']:
        assert set(old) - set(unlocked) <= set(plan['ids'])
        assert any(c['status']=='更换' for c in plan['changes'])
        assert all(c['old_id'] in unlocked for c in plan['changes'] if c['status']=='更换')
        assert sum(c['cost'] for c in plan['changes']) == plan['pricing']['total'] <= 2000
        assert all(c['cost']==0 for c in plan['changes'] if c['status']=='保留')
        assert plan['gains'] and plan['compatibility']['status']=='基础规则通过'
    incomplete = recommend_builds(2000,['C02','G03'],'2K游戏',upgrade_mode=True,replaceable_ids=['G03'])
    assert not incomplete['plans'] and incomplete['baseline']['missing']
    print('通过：完整旧机、锁定与可换清单、升级差分、缺失配件提示、新购成本不超预算')

    file = export_pdf(saved)
    pages = PdfReader(BytesIO(file)).pages
    assert len(pages) >= 4 and '升级配件变化' in pages[1].extract_text()
    assert 'AI 电脑装机顾问 V3.1' in pages[0].extract_text()
    workbook = load_workbook(BytesIO(export_xlsx(saved)))
    assert len(workbook.sheetnames)==7
    assert workbook['装机方案总览']['B6'].value == saved['plans'][0]['pricing']['total']
    text, trace, mode = answer(session,'导出全部方案 PDF','offline')
    assert any(t['name']=='export_build' and t['result']['filename'].endswith('.pdf') for t in trace)
    ids = comparison_request('RTX 4060 和 RX 7600 对比哪个好？')
    assert set(ids)=={'G04','G05'}
    report = compare_hardware(ids, old)
    assert len(report['parts'])==2 and all(r['compatibility'] for r in report['parts'])
    text,trace,mode = answer(session,'RTX 4060 和 RX 7600 对比哪个好？','offline')
    assert any(t['name']=='compare_hardware' and t['status']=='成功' for t in trace)
    print('通过：原生 PDF 中文报告、Excel 数值、真实导出工具和同类别硬件比较')

    code = '''from services import database as d
p=d.get_profile('upgrade-test')
assert p['upgrade_mode'] and set(p['replaceable_ids'])=={'C02','G03','R01'} and p['budget']==2000
assert d.build_history('upgrade-test')[0]['data']['upgrade_mode']
'''
    subprocess.run([sys.executable,'-c',code],check=True)
    evaluation = evaluate_rag('local')
    assert evaluation['questions']==60 and len(evaluation['details'])==180
    assert {m['method'] for m in evaluation['metrics']}=={'关键词','向量','混合 RRF'}
    for metrics in evaluation['metrics']:
        assert all(0<=metrics[k]<=1 for k in ('hit','recall','precision','mrr'))
    print('通过：跨进程升级设置与快照持久化、60题三方法真实 RAG 评估')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='pc-advisor-v21-test-') as directory:
        env = os.environ | {'PC_ADVISOR_BASELINE_CATALOG':'1', 'PC_ADVISOR_RUNTIME':directory, 'EMBEDDING_MODE':'local'}
        subprocess.run([sys.executable, '-c', 'from scripts.v21_test import verify; verify()'], env=env, check=True)
