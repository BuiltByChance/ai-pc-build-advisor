"""将显式用途、游戏和分辨率保存为可解释的推荐约束。"""
import re

RESOLUTIONS = {'1080p': '1080P / FHD', '1440p': '2K / 1440P', '2160p': '4K / 2160P'}
WORKLOADS = {'gaming': '游戏', 'esports': '电竞 / 高刷', 'mixed': '游戏 + 剪辑',
             'creator': '专业创作', 'office': '办公 / 日常'}
GAMES = {'CS2': ('cs2', '反恐精英'), '无畏契约': ('无畏契约', '瓦罗兰特', 'valorant'),
         '英雄联盟': ('英雄联盟', 'lol'), '黑神话：悟空': ('黑神话', '悟空'),
         '赛博朋克 2077': ('赛博朋克', '2077'), '荒野大镖客 2': ('荒野大镖客',),
         'Apex Legends': ('apex',), '原神': ('原神',), '绝地求生': ('pubg', '绝地求生')}


def infer_patch(text):
    """只返回文本中明确出现的维度，避免覆盖历史需求。"""
    text = (text or '').lower()
    patch = {}
    if re.search(r'2160p?|4\s*k|uhd', text):
        patch['resolution'] = '2160p'
    elif re.search(r'1440p?|2\s*k|qhd', text):
        patch['resolution'] = '1440p'
    elif re.search(r'1080p?|fhd', text):
        patch['resolution'] = '1080p'
    no_games = re.compile(r'(?:不再|基本不|完全不|从不|不)(?:打|玩)?(?:任何)?游戏')
    gaming_text = no_games.sub('', text)
    games = [name for name, aliases in GAMES.items() if any(alias in gaming_text for alias in aliases)]
    if games or no_games.search(text):
        patch['games'] = games
    editing = any(x in text for x in ('剪辑', '剪视频', '渲染', '建模', '创作', '视频', 'davinci')) or bool(re.search(r'\bpr\b', text))
    gaming = any(x in gaming_text for x in ('游戏', '打游戏', '3a', '电竞', '高刷', 'fps', '玩')) or bool(games)
    if editing and gaming:
        patch['workload'] = 'mixed'
    elif editing:
        patch['workload'] = 'creator' if any(x in text for x in ('专业', '重度', '主要', '渲染', '建模', '4k')) else 'mixed'
    elif any(x in gaming_text for x in ('电竞', '高刷', 'fps', 'cs2', '无畏契约', '瓦罗兰特', 'valorant')):
        patch['workload'] = 'esports'
    elif gaming:
        patch['workload'] = 'gaming'
    elif any(x in text for x in ('办公', '上网', '文档', '学习','编程','写代码','wps','office')):
        patch['workload'] = 'office'
        patch['games'] = []
    return patch


def demand_profile(usage='', existing=None, **explicit):
    profile = {'resolution': '1080p', 'workload': 'gaming', 'games': []}
    if existing:
        profile.update(existing)
    profile.update(infer_patch(usage))
    profile.update({key: value for key, value in explicit.items() if value is not None})
    generic_games = {'2k', '4k', '1080p', '1440p', '2160p', '3a', '游戏', '电竞', '办公', '高刷'}
    profile['games'] = list(dict.fromkeys(str(game).strip() for game in profile.get('games', []) if str(game).strip() and str(game).strip().lower() not in generic_games))
    return {key: profile[key] for key in ('resolution', 'workload', 'games')}


def targets(demand):
    resolution = demand['resolution']
    workload = demand['workload']
    esports = workload == 'esports'
    gaming_target = {'1080p': 53, '1440p': 72, '2160p': 89}[resolution]
    if workload == 'office':
        gaming_target = 35
    cpu_gpu_ratio = 1.30 if esports else {'1080p': 1.08, '1440p': .90, '2160p': .74}[resolution]
    ram_target = 64 if workload == 'creator' else 32 if workload == 'mixed' else 16
    storage_target = 2000 if workload == 'creator' else 1000 if workload in ('mixed', 'gaming', 'esports') else 500
    return {'gaming_target': gaming_target, 'cpu_gpu_ratio': cpu_gpu_ratio,
            'ram_target': ram_target, 'storage_target': storage_target,
            'creator_weight': {'gaming': .25, 'esports': .15, 'mixed': .48, 'creator': .70, 'office': .20}[workload]}
