"""可复现的离线集成验证，使用临时数据库，不影响答辩会话。"""
import os
import subprocess
import sys
import tempfile


def verify():
    from io import BytesIO
    from openpyxl import load_workbook
    from services import database as db, hardware_service as hw
    from services.advisor import answer
    from services.rag_service import retrieve_hardware_knowledge, warm_index
    from services.export_service import export_xlsx

    db.initialize()
    session = db.create_session('smoke', 'smoke')
    assert len(db.catalog()) == 75
    info = warm_index('local')
    assert info['documents'] == 15 and info['chunks'] >= 30
    docs = retrieve_hardware_knowledge('AM5 B760 CPU 主板插槽不兼容', 'local')
    assert docs and any('处理器' in d['source'] for d in docs)
    assert all(d['citation'] and d['section'] and d['mode'] == 'local' for d in docs)
    events = []
    text, trace, mode = answer(session, '我有5000元预算，主要玩2K游戏，偶尔剪视频。', 'offline', events.append)
    assert mode == '本地规则演示' and all(t['status'] == '成功' for t in trace)
    assert len(events) == len(trace) * 2 and {e['phase'] for e in events} == {'start', 'finish'}
    assert db.get_profile(session)['demand'] == {'resolution': '1440p', 'workload': 'mixed', 'games': []}
    plans = db.build_history(session)[0]['data']['plans']
    assert len(plans) == 3
    for plan in plans:
        assert plan['pricing']['total'] <= 5000
        assert plan['pricing']['total'] == sum(x['cost'] for x in plan['pricing']['items'])
        assert plan['compatibility']['status'] == '基础规则通过'
        assert all(0 <= plan['metrics'][k] <= 100 for k in ('gaming', 'creator', 'upgrade', 'fit'))
        assert sum(item['cost'] for item in plan['allocation']) == plan['pricing']['total']
        assert hw.export_csv(plan).decode('utf-8-sig').find('总支出') >= 0
    workbook = load_workbook(BytesIO(export_xlsx(db.build_history(session)[0]['data'])))
    assert len(workbook.sheetnames) == 7
    assert workbook['装机方案总览']['B6'].value == plans[0]['pricing']['total']
    print('通过：75 款硬件、15 篇 RAG、结构化需求、混合排名、预算内三套方案、工具事件与 Excel')

    # 新 Python 进程读取同一个 SQLite 文件，实际验证跨重启的持久化。
    code = '''from services import database as d
from services.advisor import answer
assert d.get_profile('smoke')['budget'] == 5000
assert d.get_profile('smoke')['demand']['resolution']=='1440p'
text,trace,mode=answer('smoke','我已经有一张 RTX 4060 显卡了。','offline')
assert d.get_profile('smoke')['owned_ids']==['G04']
assert len(d.build_history('smoke'))==2
for p in d.build_history('smoke')[0]['data']['plans']:
    items=p['pricing']['items']
    assert any(r['id']=='G04' and r['cost']==0 and r['owned'] for r in items)
    assert p['pricing']['total'] <= 5000
assert all(t['status']=='成功' for t in trace)
assert d.get_profile('smoke')['demand']['resolution']=='1440p'
'''
    subprocess.run([sys.executable, '-c', code], check=True)
    assert db.get_profile(session)['owned_ids'] == ['G04']
    latest = db.build_history(session)[0]['data']
    assert latest['plans'][0]['ids'][0] != 'C11', '已有 RTX 4060 时游戏方案应避免高档 CPU 过配'
    wb = load_workbook(BytesIO(export_xlsx(latest)))
    gpu_row = next(row for row in wb['1-游戏性能优先'].iter_rows(values_only=True) if row[0] == 'G04')
    assert gpu_row[4] == 0 and gpu_row[5] == '已有'
    assert wb['装机方案总览']['B6'].value == latest['plans'][0]['pricing']['total']
    text, trace, mode = answer(session, '导出全部方案 Excel', 'offline')
    assert any(e['name'] == 'export_build' and e['result']['filename'].endswith('.xlsx') for e in trace)
    text, trace, mode = answer(session, '对比上一次配置', 'offline')
    assert any(e['name'] == 'compare_builds' and e['status'] == '成功' for e in trace)
    other = db.create_session('isolated', 'isolated')
    assert db.get_profile(other)['owned_ids'] == []
    print('通过：跨进程恢复分辨率和预算、已有 RTX 4060 零成本、Excel 数值及历史对比、会话隔离')

    result = hw.check_compatibility(['C04', 'M06'])
    assert result['status'] == '不兼容'
    assert result['checks'][0]['rule'] == 'CPU / 主板插槽'
    assert result['missing']
    assert hw.check_compatibility(['C10', 'M05'])['status'] == '不兼容'
    assert not hw.recommend_builds(100)['plans']
    assert hw.recommend_builds(100)['minimum_budget'] > 100
    assert not hw.recommend_builds(5000, ['C04', 'M06'])['plans']
    high_resolution = hw.recommend_builds(5000, [], '主要玩2K 3A 游戏')
    esports = hw.recommend_builds(5000, [], '主要玩CS2 电竞高刷')
    assert high_resolution['targets']['cpu_gpu_ratio'] < esports['targets']['cpu_gpu_ratio']
    assert high_resolution['plans'][0]['ids'] != esports['plans'][0]['ids']
    print('通过：插槽与主板供电冲突、预算不足、固定配件冲突、2K/电竞差异、推荐去过配')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='pc-advisor-test-') as directory:
        # Chroma 在 Windows 上持有文件句柄，使用子进程确保测试完成后可以清理。
        env = os.environ | {'PC_ADVISOR_BASELINE_CATALOG':'1', 'PC_ADVISOR_RUNTIME': directory}
        subprocess.run([sys.executable, '-c', 'from scripts.smoke_test import verify; verify()'], env=env, check=True)
