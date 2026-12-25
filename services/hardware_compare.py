"""同类别硬件比较与目录型号识别。"""
import re

from services.database import catalog
from services.hardware_service import normalize, check_parts
from config.constants import CATEGORIES


def mentioned_parts(question):
    """按文本位置保留不同型号，优先匹配较长的型号，支持同类别对比。"""
    # Monetary amounts can share the digits of a short CPU model (e.g. Ryzen 5500).
    question_without_prices = re.sub(r'(?<![A-Za-z0-9])(?:[¥￥]\s*)?\d+(?:[,，]\d{3})*(?:\.\d+)?\s*[万千kK]?\s*(?:元|块|人民币)', '金额', question)
    question_without_prices = re.sub(r'(预算\s*(?:为|是|提高到|提升到|调整为|调整到|改为|改成|增加到|降到|控制在|上限|不超过|大约|约|只有)?\s*)\d+(?:[,，]\d{3})*(?:\.\d+)?\s*[万千kK]?', r'\1金额', question_without_prices)
    question_without_prices = re.sub(r'(?<![A-Za-z0-9])\d+(?:[,，]\d{3})*(?:\.\d+)?\s*[万千kK]?\s*(?=预算)', '金额', question_without_prices)
    text = normalize(question_without_prices)
    matches = []
    for part in catalog():
        aliases = [normalize(part['name'])]
        if part['category'] == 'gpu':
            match = re.search(r'(?:RTX|RX)\s*\d{4}\s*(?:SUPER|XT|Ti)?', part['name'], re.I)
            if match:
                aliases.append(normalize(match.group()))
        elif part['category'] == 'cpu':
            match = re.search(r'\d{4,5}(?:X3D|KF|F|X|G)?', part['name'], re.I)
            if match:
                aliases.append(normalize(match.group()))
        elif part['category'] == 'motherboard':
            aliases.append(normalize(part['name'].split(' 主板')[0]))
            match = re.match(r'[A-Z]\d{3}', part['name'])
            if match:
                aliases.append(normalize(match.group()))
        if re.search(r'(?<![a-zA-Z0-9])' + part['id'] + r'(?![a-zA-Z0-9])', question, re.I):
            aliases.append(part['id'].lower())
        for alias in set(aliases):
            location = text.find(alias)
            if location >= 0:
                matches.append((location, location + len(alias), part))
    accepted = []
    seen = set()
    for begin, end, part in sorted(matches, key=lambda m: (-(m[1] - m[0]), m[0], m[2]['id'])):
        if part['id'] not in seen and not any(begin < upper and end > lower for lower, upper, _ in accepted):
            accepted.append((begin, end, part))
            seen.add(part['id'])
    return [part for _, _, part in sorted(accepted, key=lambda m: m[0])]


def comparison_request(question):
    if not any(word in question.lower() for word in ('对比', '比较', '哪个好', '哪个更', '选哪个', '区别', 'vs')):
        return []
    parts = mentioned_parts(question)
    return [p['id'] for p in parts] if len(parts) >= 2 and len({p['category'] for p in parts}) == 1 else []


def compare_hardware(ids, owned_ids=None):
    lookup = {p['id']: p for p in catalog()}
    ids = list(dict.fromkeys(ids))
    if not 2 <= len(ids) <= 4:
        raise ValueError('请选择 2–4 个同类别目录型号。')
    if any(i not in lookup for i in ids):
        raise ValueError('存在未知硬件 ID。')
    parts = [lookup[i] for i in ids]
    category = parts[0]['category']
    if any(p['category'] != category for p in parts):
        raise ValueError('单品比较需要同一种硬件类别。')
    existing = [lookup[i] for i in (owned_ids or []) if i in lookup and lookup[i]['category'] != category]
    rows = []
    for p in parts:
        row = {'id': p['id'], 'name': p['name'], 'reference_price': p['price'],
               'game_index': p['game'] if category in ('cpu', 'gpu', 'ram', 'ssd') else None,
               'creator_index': p['creator'] if category in ('cpu', 'gpu', 'ram', 'ssd') else None,
               'power': p['watts'] or None, 'capacity': p['capacity'] or None, 'socket': p['socket'],
               'memory_type': p['memory'], 'form': p['form'], 'length': p['length'] or None,
               'required_psu': p.get('psu_minimum') or None, 'notes': p['notes']}
        row['compatibility'] = check_parts(existing + [p]) if existing else None
        rows.append(row)
    return {'category': CATEGORIES[category], 'parts': rows,
            'price_note': '目录参考价和课堂相对评分，兼容性基于已登记其他配件；待补齐时只能判断当前已知规则。'}
