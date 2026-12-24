"""可复现的离线集成验证，使用临时数据库，不影响答辩会话。"""
import os
import subprocess
import sys
import tempfile


def verify():
    from services import database as db, hardware_service as hw
    from services.advisor import answer
    from services.rag_service import retrieve_hardware_knowledge

    db.initialize()
    session = db.create_session('smoke', 'smoke')
    assert len(db.catalog()) == 52
    docs = retrieve_hardware_knowledge('AM5 B760 CPU 主板插槽不兼容')
    assert docs and any('处理器' in d['source'] for d in docs)
    text, trace, mode = answer(session, '我有5000元预算，主要打游戏，偶尔剪视频。', 'offline')
    assert mode == '本地规则演示' and all(t['status'] == '成功' for t in trace)
    plans = db.build_history(session)[0]['data']['plans']
    assert len(plans) == 3
    for plan in plans:
        assert plan['pricing']['total'] <= 5000
        assert plan['pricing']['total'] == sum(x['cost'] for x in plan['pricing']['items'])
        assert plan['compatibility']['status'] == '基础规则通过'
        assert hw.export_csv(plan).decode('utf-8-sig').find('总支出') >= 0
    print('通过：RAG、预算内三套方案、实际工具记录、价格与 CSV')

    # 新 Python 进程读取同一个 SQLite 文件，实际验证跨重启的持久化。
    code = '''from services import database as d
from services.advisor import answer
assert d.get_profile('smoke')['budget'] == 5000
text,trace,mode=answer('smoke','我已经有一张 RTX 4060 显卡了。','offline')
assert d.get_profile('smoke')['owned_ids']==['G04']
assert len(d.build_history('smoke'))==2
for p in d.build_history('smoke')[0]['data']['plans']:
    items=p['pricing']['items']
    assert any(r['id']=='G04' and r['cost']==0 and r['owned'] for r in items)
    assert p['pricing']['total'] <= 5000
assert all(t['status']=='成功' for t in trace)
'''
    subprocess.run([sys.executable, '-c', code], check=True)
    assert db.get_profile(session)['owned_ids'] == ['G04']
    other = db.create_session('isolated', 'isolated')
    assert db.get_profile(other)['owned_ids'] == []
    print('通过：跨进程读取预算、已有显卡零成本、历史方案及多会话隔离')

    result = hw.check_compatibility(['C04', 'M06'])
    assert result['status'] == '不兼容'
    assert result['checks'][0]['rule'] == 'CPU / 主板插槽'
    assert result['missing']
    assert not hw.recommend_builds(100)['plans']
    assert hw.recommend_builds(100)['minimum_budget'] > 100
    assert not hw.recommend_builds(5000, ['C04', 'M06'])['plans']
    print('通过：不兼容配置、预算不足、固定配件冲突')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='pc-advisor-test-') as directory:
        # Chroma 在 Windows 上持有文件句柄，使用子进程确保测试完成后可以清理。
        env = os.environ | {'PC_ADVISOR_RUNTIME': directory}
        subprocess.run([sys.executable, '-c', 'from scripts.smoke_test import verify; verify()'], env=env, check=True)
