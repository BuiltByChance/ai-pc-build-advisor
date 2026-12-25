"""Offline regression for bounded candidate ranking, validation and fallback."""
import json
import os
import subprocess
import sys
import tempfile


def verify():
    from services import database as db, hardware_service as hw, catalog_admin, configuration_editor as editor
    from services.constraints import meets_constraint
    from tools.hardware_tools import make_tools

    db.initialize()
    profile = {'budget': 6000, 'usage': '主要打2K游戏偶尔剪视频', 'owned_ids': ['G04'],
               'constraints': {'min_ram_gb': 32, 'min_ssd_gb': 1000, 'reserve': 300}}
    session = db.create_session('LLM 候选重排序回归')
    db.save_profile(session, profile)
    stored = db.get_profile(session)
    args = (stored['budget'], stored['owned_ids'], stored['usage'], stored['demand'], stored['constraints'])
    baseline = hw.recommend_builds(*args)
    assert len(baseline['plans']) == 3 and 'rerank' not in baseline

    def choose_alternatives(groups, context):
        assert context['purchase_budget'] == 5700 and context['owned_ids'] == ['G04']
        return {'rankings': [{'strategy': key, 'order': [c['id'] for c in reversed(options)], 'priority': 'fit'}
                             for key, options in groups.items()]}

    trace = []
    tools = {tool.name: tool for tool in make_tools(session, trace, recommendation_reranker=choose_alternatives)}
    result = json.loads(tools['recommend_builds'].invoke({}))
    data = db.build_history(session)[0]['data']
    audit = data['rerank']
    assert audit['status'] == result['rerank']['status'] == 'applied'
    assert audit['candidate_count'] <= 12 and audit['changed_count'] > 0
    assert [p['ids'] for p in data['plans']] != [p['ids'] for p in baseline['plans']]
    assert len({tuple(p['ids']) for p in data['plans']}) == len(data['plans']) == 3
    lookup = {p['id']: p for p in db.catalog()}
    for group, plan in zip(audit['groups'], data['plans']):
        assert group['selected'] == group['model_order'][0] == plan['rerank_candidate_id']
        selected = next(option for option in group['candidates'] if option['id'] == group['selected'])
        assert selected['ids'] == plan['ids'] and selected['price'] == plan['pricing']['total'] <= 5700
        assert hw.check_compatibility(plan['ids'])['status'] == '基础规则通过'
        assert all(meets_constraint(lookup[i], stored['constraints']) for i in plan['ids'])
        assert any(i['id'] == 'G04' and i['owned'] and i['cost'] == 0 for i in plan['pricing']['items'])

    def invalid_order(groups, context):
        return {'rankings': [{'strategy': key, 'order': ['invented-candidate'], 'priority': 'fit'} for key in groups]}

    def unavailable(groups, context):
        raise TimeoutError('simulated timeout')

    for bad_model in (invalid_order, unavailable):
        fallback = hw.recommend_builds(*args, reranker=bad_model)
        assert fallback['rerank']['status'] == 'fallback'
        assert [p['ids'] for p in fallback['plans']] == [p['ids'] for p in baseline['plans']]

    assert not hw.recommend_builds(100, reranker=choose_alternatives)['plans']

    latest = db.build_history(session)[0]
    for category in ('ram', 'ssd', 'case'):
        preview = editor.replacements(session, latest['id'], 'gaming', category)
        feasible = [row for row in preview['candidates'] if row['feasible']]
        if feasible:
            chosen = feasible[0]
            _, edited = editor.confirm_replacement(session, latest['id'], 'gaming', category,
                                                   chosen['new_id'], preview['revision'], chosen['new_total'])
            assert 'rerank' not in edited
            break
    else:
        raise AssertionError('测试未找到可行配置编辑')

    def change_catalog(groups, context):
        part = lookup['C01']
        catalog_admin.apply_rows([{'id': part['id'], 'price': part['price'] + 1,
                                   'source': '回归测试', 'observed_on': '2026-12-24'}])
        return choose_alternatives(groups, context)

    count = len(db.build_history(session))
    tools = {tool.name: tool for tool in make_tools(session, [], recommendation_reranker=change_catalog)}
    result = json.loads(tools['recommend_builds'].invoke({}))
    assert 'error' in result and len(db.build_history(session)) == count

    print('通过：算法默认方案、LLM 真实候选选择、预算/锁定/约束/兼容性、无效排名降级及目录更新拦截。')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='pc-advisor-rerank-') as directory:
        env = os.environ | {'PC_ADVISOR_RUNTIME': directory, 'PC_ADVISOR_BASELINE_CATALOG': '0', 'PC_ADVISOR_EXPANDED_CATALOG': '0', 'EMBEDDING_MODE': 'local'}
        subprocess.run([sys.executable, '-c', 'from scripts.rerank_test import verify; verify()'], env=env, check=True)
