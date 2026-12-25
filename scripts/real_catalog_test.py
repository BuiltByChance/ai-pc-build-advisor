"""Verify the public W51 data snapshot without touching the user's runtime."""
import csv
import os
import subprocess
import sys
import tempfile
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO


def verify():
    from openpyxl import load_workbook
    from config.settings import REAL_CATALOG_DIR
    from services import catalog_admin, database, hardware_service
    from services.advisor import answer
    from services.export_service import export_xlsx

    def read(name):
        with (REAL_CATALOG_DIR / name).open(encoding='utf-8-sig', newline='') as file:
            return list(csv.DictReader(file))

    market = read('market_latest.csv')
    history = read('market_weekly.csv')
    assert len(market) == len({(x['site'], x['product_id']) for x in market}) == 2330
    assert len(history) == 9480
    assert len(read('verified_specs.csv')) == 126
    for row in history:
        usd = row['price_usd']
        if usd:
            converted = (Decimal(usd) * Decimal('6.7060')).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
            assert int(row['price_cny_ref']) == converted
        else:
            assert not row['price_cny_ref']
        assert row['source_url'].startswith('https://')

    database.initialize()
    assert len(database.catalog()) == 126
    assert hardware_service.search_hardware('Core Ultra 5 225F')[0]['watts'] == 121
    assert len(catalog_admin.price_history('C01')) == 2
    rev = database.revision('catalog')
    database.initialize()
    assert database.revision('catalog') == rev
    assert len(catalog_admin.price_history('C01')) == 2

    sid = database.create_session('真实目录验证', 'real-data')
    _, trace, mode = answer(sid, '预算5000元，主要玩2K游戏，偶尔剪视频。', 'offline')
    assert mode == '本地规则演示' and all(item['status'] == '成功' for item in trace)
    result = database.build_history(sid)[0]['data']
    assert len(result['plans']) == 3
    for plan in result['plans']:
        assert plan['pricing']['total'] <= 5000
        assert plan['compatibility']['status'] == '基础规则通过'
    assert len(load_workbook(BytesIO(export_xlsx(result))).sheetnames) == 7

    catalog_admin.apply_rows([{'id': 'C01', 'price': 501, 'source': '手工维护验证',
                               'observed_on': '2026-12-24'}])
    database.initialize()
    assert hardware_service.search_hardware('C01')[0]['price'] == 501
    print('真实目录验证通过：市场记录、历史报价、人民币换算、一次性导入、价格历史、推荐、导出、用户维护价格。')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='pc-advisor-real-catalog-') as directory:
        env = os.environ | {'PC_ADVISOR_RUNTIME': directory, 'PC_ADVISOR_BASELINE_CATALOG': '0', 'PC_ADVISOR_EXPANDED_CATALOG': '0',
                            'EMBEDDING_MODE': 'local'}
        subprocess.run([sys.executable, '-c', 'from scripts.real_catalog_test import verify; verify()'],
                       env=env, check=True)
