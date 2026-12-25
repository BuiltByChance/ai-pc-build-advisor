"""Regression test for conversational budget deltas and constrained component replacement."""
import os
import subprocess
import sys
import tempfile
from io import BytesIO


def verify():
    from openpyxl import load_workbook
    from services import database as db
    from services.advisor import answer
    from services.export_service import export_xlsx
    from services.conversation_adjustments import component_intent, relative_budget

    db.initialize()
    assert relative_budget('再加1000元', 5000)['budget'] == 6000
    assert relative_budget('预算减少五百元', 6000)['budget'] == 5500
    assert relative_budget('预算提高到6500元', 5000) is None
    assert relative_budget('预算提高一点', 5000)['error']
    assert relative_budget('预算减少10000元', 5000)['error']
    assert component_intent('显卡更贵吗？') is None

    session = db.create_session('相对预算')
    answer(session, '我有5000元预算，主要打游戏，偶尔剪视频。', 'offline')
    initial = db.build_history(session)[0]
    for question, expected in [('再加1000元', 6000), ('预算减少500元', 5500)]:
        text, trace, _ = answer(session, question, 'offline')
        assert db.get_profile(session)['budget'] == expected
        assert f'{expected:,}' in text
        snapshot = db.build_history(session)[0]['data']
        assert len(snapshot['plans']) == 3
        assert all(p['pricing']['total'] <= expected and p['compatibility']['status'] == '基础规则通过' for p in snapshot['plans'])
        assert any(event['name']=='update_profile' and event['status']=='成功' for event in trace)

    previous = db.build_history(session)[0]
    old_plan = next(plan for plan in previous['data']['plans'] if plan['strategy']=='gaming')
    _, trace, _ = answer(session,'总预算加1000元，显卡换贵一点，其他尽量保留。','offline')
    snapshot = db.build_history(session)[0]['data']
    adjustment = snapshot['adjustment']
    assert db.get_profile(session)['budget'] == 6500
    assert adjustment['new_price'] > adjustment['old_price']
    assert adjustment['retained_count'] == 7 and adjustment['extra_changes'] == 0
    assert len(set(snapshot['plans'][0]['ids']) & set(old_plan['ids'])) == 7
    assert {'adjust_component_price','calculate_price','check_compatibility'}.issubset({e['name'] for e in trace if e['status']=='成功'})
    assert load_workbook(BytesIO(export_xlsx(snapshot))).sheetnames

    answer(session,'只换更便宜的显卡，其他不变。','offline')
    snapshot = db.build_history(session)[0]['data']
    assert snapshot['adjustment']['new_price'] < snapshot['adjustment']['old_price']
    assert snapshot['adjustment']['extra_changes'] == 0 and snapshot['adjustment']['keep_others']
    prior_id=db.build_history(session)[0]['id']
    answer(session,'预算减少10000元','offline')
    assert db.get_profile(session)['budget']==6500 and db.build_history(session)[0]['id']==prior_id

    fallback=db.create_session('最少联动')
    answer(fallback,'我有5000元预算，主要打游戏，偶尔剪视频。','offline')
    previous=db.build_history(fallback)[0]['id']
    text,_,_=answer(fallback,'只换更贵的显卡，其他不变。','offline')
    assert '原方案已保留' in text and db.build_history(fallback)[0]['id']==previous
    answer(fallback,'显卡换贵一点，其他尽量保留。','offline')
    snapshot=db.build_history(fallback)[0]['data']
    assert snapshot['adjustment']['extra_changes']==1
    assert snapshot['adjustment']['retained_count']==6
    assert snapshot['plans'][0]['pricing']['total']<=5000

    session2=db.create_session('锁定已有配件')
    answer(session2,'5000元预算，主要打游戏，我已有一张RTX 4060显卡。','offline')
    for question, expected in [('预算减少500元，已有显卡继续保留。', 4500),
                               ('预算再加1000元，保留已有显卡。', 5500),
                               ('预算减少1000元，已有显卡保持不变。', 4500)]:
        previous_id = db.build_history(session2)[0]['id']
        text, trace, mode = answer(session2, question, 'offline')
        assert mode == '本地规则演示' and db.clarification(session2) is None, text
        assert db.get_profile(session2)['budget'] == expected and db.get_profile(session2)['owned_ids'] == ['G04']
        latest = db.build_history(session2)[0]
        assert latest['id'] != previous_id and len(latest['data']['plans']) == 3
        for plan in latest['data']['plans']:
            assert plan['pricing']['total'] <= expected and plan['compatibility']['status'] == '基础规则通过'
            assert any(i['id'] == 'G04' and i['owned'] and i['cost'] == 0 for i in plan['pricing']['items'])
    prior_id=db.build_history(session2)[0]['id']
    text,_,_=answer(session2,'把显卡换便宜一点。','offline')
    assert '锁定' in text and db.build_history(session2)[0]['id']==prior_id
    # Resume a saved clarification produced by the old repeated-question behavior.
    db.save_clarification(session2, {'missing': ['gpu'], 'missing_owned': ['gpu'], 'original': '已有显卡继续保留。'})
    text, _, mode = answer(session2, '已有显卡继续保留。', 'offline')
    assert mode == '本地规则演示' and db.clarification(session2) is None, text
    assert db.get_profile(session2)['owned_ids'] == ['G04']
    # A new unconfirmed card must still trigger clarification even with a remembered GPU.
    text, _, mode = answer(session2, '我已经有一张新显卡了，重新推荐。', 'offline')
    assert mode == '需求澄清' and 'gpu' in db.clarification(session2)['missing']
    assert db.get_profile(session2)['owned_ids'] == ['G04']

    unknown = db.create_session('首次已有显卡型号缺失')
    text, _, mode = answer(unknown, '4000元预算，主要打游戏，已有显卡继续保留。', 'offline')
    assert mode == '需求澄清' and 'gpu' in db.clarification(unknown)['missing']
    assert not db.build_history(unknown)

    empty=db.create_session('缺少原预算')
    text,_,_=answer(empty,'再加500元','offline')
    assert db.get_profile(empty)['budget'] is None and '还没有' in text
    print('通过：相对预算、组合调整、严格保留、最少联动、锁定已有硬件、记忆复用与未知型号澄清、无效预算及导出。')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='pc-advisor-adjustment-') as directory:
        env=os.environ | {'PC_ADVISOR_RUNTIME':directory,'PC_ADVISOR_BASELINE_CATALOG':'0','PC_ADVISOR_EXPANDED_CATALOG':'0','EMBEDDING_MODE':'local'}
        subprocess.run([sys.executable,'-c','from scripts.conversation_adjustment_test import verify; verify()'],env=env,check=True)
