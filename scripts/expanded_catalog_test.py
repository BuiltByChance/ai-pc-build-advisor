"""Validate the sourced default catalog, recommendation, memory and export in isolation."""
import os
import subprocess
import sys
import tempfile
from io import BytesIO


def verify():
    from openpyxl import load_workbook
    from services import database as db, hardware_service as hw
    from services.advisor import answer
    from services.export_service import export_xlsx

    db.initialize()
    parts = db.catalog()
    assert len(parts) == 739 and len({p['id'] for p in parts}) == len(parts)
    assert all(p['price'] > 0 and p['price_date'] and p['price_source'] != '课程参考目录' for p in parts)
    assert sum('benchmark' in p for p in parts) == 214
    assert not hw.search_hardware('G04') and hw.search_hardware('RTX 4060')[0]['id'] == 'GREAL4060V2'
    with db.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM price_history WHERE source='课程参考目录'").fetchone()[0] == 0
    rev = db.revision('catalog')
    db.initialize()
    assert db.revision('catalog') == rev

    def validate(result, budget, requires_plans=True):
        assert bool(result['plans']) == requires_plans
        for plan in result['plans']:
            assert plan['pricing']['total'] <= budget
            assert plan['compatibility']['status'] == '基础规则通过'
            assert plan['benchmark_evidence']
            assert all(item['price_source'] != '课程参考目录' for item in plan['pricing']['items'])

    for budget, usage in [(2500, '办公'), (5000, '1080P游戏'), (8500, '4K游戏'), (12000, '视频剪辑建模')]:
        result = hw.recommend_builds(budget, usage=usage)
        validate(result, budget, budget != 2500)
        print(budget, usage, [p['pricing']['total'] for p in result['plans']], result.get('message'), flush=True)

    session = db.create_session('真实目录多轮验证')
    for question, budget in [('预算5000元，主要玩2K游戏偶尔剪辑', 5000),
                             ('我已有显卡 ASUS Dual GeForce RTX 4060 V2 OC Edition 8GB GDDR6', 5000),
                             ('再加1000元', 6000), ('固态换贵一点，其他尽量保留', 6000)]:
        _, trace, mode = answer(session, question, 'offline')
        assert mode == '本地规则演示' and db.get_profile(session)['budget'] == budget
        data = db.build_history(session)[0]['data']
        validate(data, budget)
        owned = set(db.get_profile(session)['owned_ids'])
        for plan in data['plans']:
            assert owned.issubset(plan['ids'])
            assert all(item['cost'] == 0 for item in plan['pricing']['items'] if item['id'] in owned)
        workbook = load_workbook(BytesIO(export_xlsx(data)))
        assert len(workbook.sheetnames) == 1 + 2 * len(data['plans'])
    assert db.get_profile(session)['owned_ids'] == ['GREAL4060V2']

    def rank(groups, context):
        assert all(candidate['benchmark_evidence'] for candidates in groups.values() for candidate in candidates)
        return {'rankings': [{'strategy': strategy, 'order': [p['id'] for p in reversed(options)], 'priority': 'fit'}
                             for strategy, options in groups.items()]}

    result = hw.recommend_builds(8500, usage='2K游戏剪辑', reranker=rank)
    validate(result, 8500)
    assert result['rerank']['status'] == 'applied'
    assert db.delete_session(session) and not db.list_sessions()
    print('扩展目录验证通过：数据来源、测量、低预算处理、多轮记忆、调整、导出和候选重排序。', flush=True)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='pc-advisor-expanded-') as directory:
        env = os.environ | {'PC_ADVISOR_RUNTIME': directory, 'PC_ADVISOR_BASELINE_CATALOG': '0',
                            'PC_ADVISOR_EXPANDED_CATALOG': '1', 'EMBEDDING_MODE': 'local'}
        subprocess.run([sys.executable, '-c', 'from scripts.expanded_catalog_test import verify; verify()'], env=env, check=True)
