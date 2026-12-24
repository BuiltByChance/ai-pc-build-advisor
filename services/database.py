"""由教师的 SQLite 演示数据库改造：硬件、用户画像、方案与对话。"""
import csv
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from uuid import uuid4

from config.settings import CATALOG_PATH, DATABASE
from config.constants import BOARD_CPU_LIMITS, GPU_PSU_MINIMUM
from services.requirements import demand_profile
from services.constraints import constraints_dict


def now():
    return datetime.now().isoformat(timespec='seconds')


@contextmanager
def connect():
    db = sqlite3.connect(DATABASE, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    try:
        with db:
            yield db
    finally:
        db.close()


def initialize():
    with connect() as db:
        db.executescript('''
            CREATE TABLE IF NOT EXISTS hardware(id TEXT PRIMARY KEY, category TEXT NOT NULL,
                name TEXT NOT NULL, price INTEGER NOT NULL, specs TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, title TEXT NOT NULL,
                created TEXT NOT NULL, updated TEXT NOT NULL, profile TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL REFERENCES sessions(id), role TEXT NOT NULL,
                content TEXT NOT NULL, created TEXT NOT NULL, trace TEXT NOT NULL, mode TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS builds(id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id),
                created TEXT NOT NULL, data TEXT NOT NULL);
        ''')
        with CATALOG_PATH.open(encoding='utf-8', newline='') as file:
            rows = []
            for row in csv.DictReader(file):
                specs = {key: int(row[key] or 0) for key in ('game', 'creator', 'watts', 'length', 'height', 'connectors', 'capacity')}
                specs.update({key: row[key] for key in ('socket', 'memory', 'form', 'notes')})
                specs['board_limit'] = BOARD_CPU_LIMITS.get(row['id'], 0)
                specs['psu_minimum'] = GPU_PSU_MINIMUM.get(row['id'], 0)
                rows.append((row['id'], row['category'], row['name'], int(row['price']), json.dumps(specs, ensure_ascii=False)))
            db.executemany('''INSERT INTO hardware VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                              category=excluded.category,name=excluded.name,price=excluded.price,specs=excluded.specs''', rows)


def catalog():
    with connect() as db:
        return [dict(id=r['id'], category=r['category'], name=r['name'], price=r['price'],
                     **json.loads(r['specs'])) for r in db.execute('SELECT * FROM hardware ORDER BY id')]


def create_session(title='新装机咨询', session_id=None):
    session_id = session_id or uuid4().hex[:12]
    with connect() as db:
        db.execute('INSERT OR IGNORE INTO sessions VALUES (?,?,?,?,?)',
                   (session_id, title, now(), now(), json.dumps({'budget': None, 'usage': '', 'owned_ids': [], 'demand': demand_profile(),
                                                                'constraints': constraints_dict(), 'upgrade_mode': False, 'replaceable_ids': []})))
    return session_id


def list_sessions():
    with connect() as db:
        return [dict(row) for row in db.execute('SELECT id,title,updated FROM sessions ORDER BY updated DESC')]


def get_profile(session_id):
    with connect() as db:
        row = db.execute('SELECT profile FROM sessions WHERE id=?', (session_id,)).fetchone()
    if row is None:
        raise ValueError('会话不存在')
    profile = json.loads(row['profile'])
    profile['demand'] = demand_profile('', profile.get('demand') or demand_profile(profile.get('usage', '')))
    profile['constraints'] = constraints_dict(profile.get('constraints'))
    profile['upgrade_mode'] = bool(profile.get('upgrade_mode', False))
    profile['replaceable_ids'] = [i for i in profile.get('replaceable_ids', []) if i in profile['owned_ids']]
    return profile


def save_profile(session_id, patch):
    from config.schemas import ProfilePatch
    patch = ProfilePatch.model_validate(patch)
    parts = {part['id']: part for part in catalog()}
    invalid = set(patch.owned_ids + patch.remove_owned_ids) - parts.keys()
    if invalid:
        raise ValueError(f'未知硬件 ID：{", ".join(sorted(invalid))}')
    categories = [parts[i]['category'] for i in patch.owned_ids]
    if len(categories) != len(set(categories)):
        raise ValueError('每类已有配件仅支持一个目录型号或套装，请选择唯一型号。')
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT profile FROM sessions WHERE id=?', (session_id,)).fetchone()
        profile = json.loads(row['profile'])
        if patch.budget is not None:
            profile['budget'] = patch.budget
        if patch.usage is not None and patch.usage.strip():
            profile['usage'] = patch.usage.strip()
        profile['demand'] = demand_profile(patch.usage or '', profile.get('demand') or demand_profile(profile.get('usage', '')),
                                           resolution=patch.resolution, workload=patch.workload, games=patch.games)
        owned = {parts[i]['category']: i for i in profile['owned_ids'] if i not in patch.remove_owned_ids}
        for part_id in patch.owned_ids:
            owned[parts[part_id]['category']] = part_id
        profile['owned_ids'] = list(owned.values())
        profile['constraints'] = constraints_dict(profile.get('constraints'))
        if patch.constraints is not None:
            profile['constraints'] = constraints_dict(profile['constraints'] | patch.constraints.model_dump(exclude_none=True))
        if patch.upgrade_mode is not None:
            profile['upgrade_mode'] = patch.upgrade_mode
        profile.setdefault('upgrade_mode', False)
        if patch.replaceable_ids is not None:
            if not set(patch.replaceable_ids).issubset(profile['owned_ids']):
                raise ValueError('允许替换的型号必须先登记为已有配件。')
            profile['replaceable_ids'] = list(dict.fromkeys(patch.replaceable_ids))
        profile['replaceable_ids'] = [i for i in profile.get('replaceable_ids', []) if i in profile['owned_ids']]
        db.execute('UPDATE sessions SET profile=?, updated=? WHERE id=?',
                   (json.dumps(profile, ensure_ascii=False), now(), session_id))
    return profile


def add_message(session_id, role, content, trace=None, mode=''):
    with connect() as db:
        if role == 'user':
            first = db.execute('SELECT 1 FROM messages WHERE session_id=? LIMIT 1', (session_id,)).fetchone()
            if not first:
                db.execute('UPDATE sessions SET title=? WHERE id=?', (content[:22], session_id))
        db.execute('INSERT INTO messages(session_id,role,content,created,trace,mode) VALUES (?,?,?,?,?,?)',
                   (session_id, role, content, now(), json.dumps(trace or [], ensure_ascii=False), mode))
        db.execute('UPDATE sessions SET updated=? WHERE id=?', (now(), session_id))


def history(session_id):
    with connect() as db:
        return [dict(row) | {'trace': json.loads(row['trace'])} for row in db.execute(
            'SELECT * FROM messages WHERE session_id=? ORDER BY id', (session_id,))]


def save_builds(session_id, data):
    build_id = uuid4().hex[:12]
    with connect() as db:
        db.execute('INSERT INTO builds VALUES (?,?,?,?)',
                   (build_id, session_id, now(), json.dumps(data, ensure_ascii=False)))
    return build_id


def build_history(session_id):
    with connect() as db:
        return [dict(row) | {'data': json.loads(row['data'])} for row in db.execute(
            'SELECT * FROM builds WHERE session_id=? ORDER BY rowid DESC', (session_id,))]
