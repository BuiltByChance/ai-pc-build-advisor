"""Regression coverage for ownership, changed intent and cancelled constraints."""
import json
import os
import subprocess
import sys
import tempfile


def verify():
    from services import database as db
    from services.advisor import answer
    from services.hardware_compare import mentioned_parts
    from tools.hardware_tools import make_tools

    db.initialize()

    def consult(session, question, budget, owned):
        previous = db.build_history(session)
        text, trace, mode = answer(session, question, 'offline')
        assert mode == '本地规则演示' and db.clarification(session) is None, text
        profile = db.get_profile(session)
        assert profile['budget'] == budget and set(profile['owned_ids']) == set(owned), profile
        history = db.build_history(session)
        assert len(history) > len(previous) and history[0]['data']['plans'], text
        for plan in history[0]['data']['plans']:
            assert plan['pricing']['total'] <= budget - profile['constraints']['reserve']
            assert plan['compatibility']['status'] == '基础规则通过'
            assert all(any(item['id'] == part_id and item['cost'] == 0 and item['owned']
                           for item in plan['pricing']['items']) for part_id in owned)
        return profile

    # A budget is not an inventory component, even without the currency suffix.
    session = db.create_session('金额与型号')
    consult(session, '5500预算，主要打游戏，我已有一张RTX 4060显卡，推荐装机。', 5500, ['G04'])
    assert [p['id'] for p in mentioned_parts('6500预算，已有 Ryzen 5 5500 处理器')] == ['C01']

    session = db.create_session('未知的新显卡')
    consult(session, '4000元预算，主要打游戏，我已有RTX 4060显卡。', 4000, ['G04'])
    before = len(db.build_history(session))
    text, _, mode = answer(session, '我把原来的RTX 4060显卡换成了一张新显卡，型号还不清楚，重新推荐。', 'offline')
    assert mode == '需求澄清' and db.clarification(session)['missing'] == ['gpu'], text
    assert len(db.build_history(session)) == before and db.get_profile(session)['owned_ids'] == ['G04']
    consult(session, '新显卡是RTX 4070 SUPER。', 4000, ['G09'])

    session = db.create_session('改变用途')
    consult(session, '5000元预算，主要玩CS2电竞游戏。', 5000, [])
    profile = consult(session, '用途改为办公和编程，不再玩游戏，重新推荐。', 5000, [])
    assert profile['demand']['workload'] == 'office' and profile['demand']['games'] == []

    session = db.create_session('取消容量和预留')
    consult(session, '7000元预算，主要打游戏，内存至少32GB，SSD至少1TB，预留500元。', 7000, [])
    profile = consult(session, '取消预留，内存容量要求也取消了，SSD仍至少1TB，预算不变，重新推荐。', 7000, [])
    assert profile['constraints']['min_ram_gb'] == 0
    assert profile['constraints']['min_ssd_gb'] == 1000 and profile['constraints']['reserve'] == 0

    session = db.create_session('解除DDR5冲突')
    answer(session, '6000元预算，主要玩游戏，我已有 DDR4 16GB (2×8GB) 3200 内存，必须用DDR5，请推荐配置。', 'offline')
    assert db.get_profile(session)['constraints']['memory_type'] == 'DDR5'
    assert not db.build_history(session)[0]['data']['plans']
    profile = consult(session, '取消DDR5限制，继续保留已有内存，重新推荐。', 6000, ['R01'])
    assert profile['constraints']['memory_type'] == 'any'

    # Agent tool calls cannot drop a confirmed part or reinstate a cancelled rule.
    trace = []
    tools = {tool.name: tool for tool in make_tools(session, trace, confirmed_owned_ids=['R01'],
                                                   protected_constraints=profile['constraints'], protected_profile=profile)}
    assert 'error' in json.loads(tools['update_profile'].invoke({'remove_owned_ids': ['R01']}))
    assert 'error' in json.loads(tools['configure_upgrade'].invoke({'owned_ids': ['G04']}))
    assert 'error' in json.loads(tools['set_build_constraints'].invoke({'constraints': {'memory_type': 'DDR5'}}))
    assert db.get_profile(session) == profile
    consult(session, '卖掉已有内存，预算6000元，重新推荐。', 6000, [])

    print('通过：金额识别、未知新配件、用途切换、约束取消、冲突恢复及记忆修改保护。')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='pc-advisor-intent-test-') as directory:
        env = os.environ | {'PC_ADVISOR_RUNTIME': directory, 'PC_ADVISOR_BASELINE_CATALOG': '0', 'PC_ADVISOR_EXPANDED_CATALOG': '0', 'EMBEDDING_MODE': 'local'}
        subprocess.run([sys.executable, '-c', 'from scripts.consultation_intent_test import verify; verify()'], env=env, check=True)
