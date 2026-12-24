"""可选：需要真实 API 密钥，验证 V2.1 Agent、升级工具、PDF 与语义 Embedding。"""
import os
import subprocess
import sys
import tempfile


def verify_live():
    from config.settings import model_settings
    from services import database as db
    from services.advisor import answer
    from services.rag_service import warm_index

    assert model_settings(), '需要配置支持 Tools 的大模型 API'
    info = warm_index('dashscope')
    assert info['mode'] == 'dashscope' and not info['fallback'], 'DashScope 语义向量接口不可用'
    db.initialize()
    sid = db.create_session('live-test', 'live-test')
    autonomous = 0
    for prompt in ('我有5000元预算，主要玩2K游戏，偶尔剪视频，请推荐三套配置。',
                   '我已经有一张 RTX 4060 显卡了，重新推荐。'):
        text, trace, mode = answer(sid, prompt, 'agent')
        assert mode == '真实 Agent', text
        assert any(e['name'] == 'recommend_builds' and e['status'] == '成功' for e in trace)
        autonomous += sum(e['name'] == 'recommend_builds' and e['origin'] == 'Agent 自主调用' and e['status'] == '成功' for e in trace)
        assert any(e['name'] == 'search_hardware_knowledge' and e['status'] == '成功' and e['result'][0]['mode'] == 'dashscope' for e in trace)
        assert len(db.build_history(sid)[0]['data']['plans']) == 3
        print('Agent 调用成功：' + ' → '.join(e['name'] + '(' + e['origin'] + ')' for e in trace), flush=True)
    assert db.get_profile(sid)['budget'] == 5000
    assert db.get_profile(sid)['owned_ids'] == ['G04']
    assert db.get_profile(sid)['demand']['resolution'] == '1440p'
    upgrade_id = db.create_session('旧机升级真实测试', 'live-upgrade')
    db.save_profile(upgrade_id, {'owned_ids':['C02','M02','G03','R01','S02','P03','K02','H01'], 'budget':2000,
                                'usage':'主要玩2K游戏', 'upgrade_mode':True, 'replaceable_ids':['C02','G03','R01']})
    text, trace, mode = answer(upgrade_id, '现有旧电脑已登记，预算2000元，主要玩2K游戏，只允许更换CPU、显卡和内存，推荐三套升级方案。', 'agent')
    assert mode == '真实 Agent', text
    data = db.build_history(upgrade_id)[0]['data']
    assert data['upgrade_mode'] and len(data['plans']) == 3
    assert any(e['name']=='recommend_builds' and e['status']=='成功' for e in trace)
    autonomous += sum(e['name']=='recommend_builds' and e['status']=='成功' and e['origin']=='Agent 自主调用' for e in trace)
    assert autonomous > 0, '至少一轮真实模型应自主调用推荐工具；其他轮次允许透明的服务端补全。'
    text, trace, mode = answer(upgrade_id, 'RTX 4060 和 RX 7600 对比哪个好？','agent')
    assert mode == '真实 Agent' and any(e['name']=='compare_hardware' and e['status']=='成功' for e in trace)
    text, trace, mode = answer(upgrade_id, '导出全部方案 PDF','agent')
    assert mode == '真实 Agent' and any(e['name']=='export_build' and e['status']=='成功' and e['result']['filename'].endswith('.pdf') for e in trace)
    print('通过：真实 Agent、text-embedding-v4、结构化画像、旧机升级、连续调用、单品对比及 PDF。')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='pc-advisor-v2-live-') as directory:
        env = os.environ | {'PC_ADVISOR_RUNTIME': directory, 'EMBEDDING_MODE': 'dashscope'}
        subprocess.run([sys.executable, '-c', 'from scripts.live_test import verify_live; verify_live()'], env=env, check=True)
