"""由教师的 SQLite 演示数据库改造：硬件、用户画像、方案与对话。"""
import csv
import hashlib
import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from threading import Lock
from weakref import WeakValueDictionary
from uuid import uuid4

from config.settings import CATALOG_PATH, CHECKPOINT_DB, DATABASE, KB_SOURCE_DIR, REAL_CATALOG_DIR, USE_REAL_CATALOG, USE_EXPANDED_CATALOG
from config.constants import BOARD_CPU_LIMITS, GPU_PSU_MINIMUM, STRATEGIES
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
            CREATE TABLE IF NOT EXISTS revisions(name TEXT PRIMARY KEY, value INTEGER NOT NULL);
            INSERT OR IGNORE INTO revisions VALUES ('catalog',0),('knowledge',0);
            CREATE TABLE IF NOT EXISTS hardware_metadata(id TEXT PRIMARY KEY REFERENCES hardware(id),
                source TEXT NOT NULL, observed_on TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS hardware_archive(id TEXT PRIMARY KEY REFERENCES hardware(id));
            CREATE TABLE IF NOT EXISTS price_history(id INTEGER PRIMARY KEY AUTOINCREMENT,
                hardware_id TEXT NOT NULL REFERENCES hardware(id), price INTEGER NOT NULL,
                source TEXT NOT NULL, observed_on TEXT NOT NULL, created TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS knowledge_overlays(id TEXT PRIMARY KEY, filename TEXT NOT NULL,
                content TEXT NOT NULL, enabled INTEGER NOT NULL, updated TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS knowledge_manifest(id INTEGER PRIMARY KEY CHECK(id=1), signature TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS clarifications(session_id TEXT PRIMARY KEY REFERENCES sessions(id),
                state TEXT NOT NULL);
        ''')
        db.execute('BEGIN IMMEDIATE')
        if 'workflow' not in {r['name'] for r in db.execute('PRAGMA table_info(messages)')}:
            db.execute("ALTER TABLE messages ADD COLUMN workflow TEXT NOT NULL DEFAULT '[]'")
        if 'telemetry' not in {r['name'] for r in db.execute('PRAGMA table_info(messages)')}:
            db.execute("ALTER TABLE messages ADD COLUMN telemetry TEXT NOT NULL DEFAULT '{}'")
        retained_ids = set()
        if USE_EXPANDED_CATALOG:
            with (REAL_CATALOG_DIR / 'active_import.csv').open(encoding='utf-8-sig', newline='') as file:
                retained_ids = {row['id'] for row in csv.DictReader(file) if not row['category']}
        retired_ids = []
        with CATALOG_PATH.open(encoding='utf-8', newline='') as file:
            rows = []
            for row in csv.DictReader(file):
                if USE_EXPANDED_CATALOG and row['id'] not in retained_ids:
                    retired_ids.append(row['id'])
                    continue
                specs = {key: int(row[key] or 0) for key in ('game', 'creator', 'watts', 'length', 'height', 'connectors', 'capacity')}
                specs.update({key: row[key] for key in ('socket', 'memory', 'form', 'notes')})
                specs['board_limit'] = BOARD_CPU_LIMITS.get(row['id'], 0)
                specs['psu_minimum'] = GPU_PSU_MINIMUM.get(row['id'], 0)
                rows.append((row['id'], row['category'], row['name'], int(row['price']), json.dumps(specs, ensure_ascii=False)))
            db.executemany('INSERT OR IGNORE INTO hardware VALUES (?,?,?,?,?)', rows)
        db.execute('''INSERT INTO hardware_metadata SELECT id, '课程参考目录', '2026-12-24'
                      FROM hardware WHERE id NOT IN (SELECT id FROM hardware_metadata)''')
        db.execute('''INSERT INTO price_history(hardware_id,price,source,observed_on,created)
                      SELECT h.id,h.price,m.source,m.observed_on,? FROM hardware h JOIN hardware_metadata m ON h.id=m.id
                      WHERE h.id NOT IN (SELECT hardware_id FROM price_history)''', (now(),))

        if USE_REAL_CATALOG:
            seed_real_catalog(db)
        if USE_EXPANDED_CATALOG:
            seed_expanded_catalog(db)
            retire_reference_catalog(db, retired_ids)
        sync_knowledge_revision(db)


def sync_knowledge_revision(db):
    """Invalidate cached retrieval when bundled Markdown changes after an app upgrade."""
    digest = hashlib.sha256()
    for path in sorted(KB_SOURCE_DIR.glob('*.md')):
        digest.update(path.name.encode('utf-8'))
        digest.update(path.read_bytes())
    signature = digest.hexdigest()
    prior = db.execute('SELECT signature FROM knowledge_manifest WHERE id=1').fetchone()
    if prior is None or prior['signature'] != signature:
        db.execute('INSERT INTO knowledge_manifest VALUES (1,?) ON CONFLICT(id) DO UPDATE SET signature=excluded.signature', (signature,))
        bump_revision(db, 'knowledge')


def seed_real_catalog(db):
    """Apply the dated public snapshot once, preserving user edits and retained IDs."""
    from services.catalog_admin import NUMERIC, new_part, price_record

    marker = 'public_market_2026w51'
    if db.execute('SELECT 1 FROM revisions WHERE name=?', (marker,)).fetchone():
        return
    with (REAL_CATALOG_DIR / 'active_import.csv').open(encoding='utf-8-sig', newline='') as file:
        for raw in csv.DictReader(file):
            row = {key: int(value) if value and key in ('price', *NUMERIC) else value
                   for key, value in raw.items()}
            code, price, source, observed = price_record(row)
            existing = db.execute('SELECT h.name,m.source FROM hardware h JOIN hardware_metadata m ON h.id=m.id WHERE h.id=?',
                                  (code,)).fetchone()
            if existing:
                if row['category'] or existing['source'] != '课程参考目录':
                    continue
                db.execute('UPDATE hardware SET price=? WHERE id=?', (price, code))
                db.execute('UPDATE hardware_metadata SET source=?,observed_on=? WHERE id=?', (source, observed, code))
            else:
                category, name, specs = new_part(row, code)
                db.execute('INSERT INTO hardware VALUES (?,?,?,?,?)',
                           (code, category, name, price, json.dumps(specs, ensure_ascii=False)))
                db.execute('INSERT INTO hardware_metadata VALUES (?,?,?)', (code, source, observed))
            db.execute('INSERT INTO price_history(hardware_id,price,source,observed_on,created) VALUES (?,?,?,?,?)',
                       (code, price, source, observed, now()))
    db.execute('INSERT INTO revisions VALUES (?,1)', (marker,))
    bump_revision(db, 'catalog')



def seed_expanded_catalog(db):
    """Import identified, priced SKUs once, preserving every previously issued hardware ID."""
    from services.catalog_admin import new_part, price_record

    marker = 'public_expanded_2026w51_v1'
    if db.execute('SELECT 1 FROM revisions WHERE name=?', (marker,)).fetchone():
        return
    with (REAL_CATALOG_DIR / 'expanded_catalog.json').open(encoding='utf8') as file:
        snapshot = json.load(file)
    for row in snapshot['parts']:
        code, price, source, observed = price_record(row)
        if db.execute('SELECT 1 FROM hardware WHERE id=?', (code,)).fetchone():
            continue
        category, name, specs = new_part(row, code)
        specs.update(row['details'])
        db.execute('INSERT INTO hardware VALUES (?,?,?,?,?)', (code, category, name, price, json.dumps(specs, ensure_ascii=False)))
        db.execute('INSERT INTO hardware_metadata VALUES (?,?,?)', (code, source, observed))
        db.execute('INSERT INTO price_history(hardware_id,price,source,observed_on,created) VALUES (?,?,?,?,?)',
                   (code, price, source, observed, now()))
    for code, details in snapshot['legacy_benchmarks'].items():
        existing = db.execute('SELECT specs FROM hardware WHERE id=?', (code,)).fetchone()
        if existing:
            specs = json.loads(existing['specs']) | details
            db.execute('UPDATE hardware SET specs=? WHERE id=?', (json.dumps(specs, ensure_ascii=False), code))
    with (REAL_CATALOG_DIR / 'active_provenance.csv').open(encoding='utf-8-sig', newline='') as file:
        for row in csv.DictReader(file):
            existing = db.execute('SELECT specs FROM hardware WHERE id=?', (row['id'],)).fetchone()
            if not existing:
                continue
            specs = json.loads(existing['specs'])
            specs['price_source_url'] = row['price_source_url']
            specs['price_usd'] = float(row['price_usd'])
            specs['price_currency'] = 'USD'
            specs['fx_cny'] = 6.706
            specs['price_observed_on'] = row['observed_on']
            urls = [url.rstrip('；。，') for url in re.findall(r'https?://[^\s；]+', specs.get('notes','')+' '+row['specification_basis'])]
            if urls and not specs.get('specification_url'):
                specs['specification_url'] = urls[0]
            db.execute('UPDATE hardware SET specs=? WHERE id=?', (json.dumps(specs, ensure_ascii=False), row['id']))
    db.execute('INSERT INTO revisions VALUES (?,1)', (marker,))
    bump_revision(db, 'catalog')


def retire_reference_catalog(db, retired_ids):
    """Exclude the unsupported teaching records, preserving references only for old sessions."""
    archived = db.executemany('INSERT OR IGNORE INTO hardware_archive SELECT id FROM hardware WHERE id=?',
                              [(code,) for code in retired_ids]).rowcount
    removed_prices = db.execute("DELETE FROM price_history WHERE source='课程参考目录'").rowcount
    if not db.execute('SELECT 1 FROM sessions LIMIT 1').fetchone():
        db.execute('DELETE FROM price_history WHERE hardware_id IN (SELECT id FROM hardware_archive)')
        db.execute('DELETE FROM hardware_metadata WHERE id IN (SELECT id FROM hardware_archive)')
        ids = [row['id'] for row in db.execute('SELECT id FROM hardware_archive')]
        db.execute('DELETE FROM hardware_archive')
        db.executemany('DELETE FROM hardware WHERE id=?', [(code,) for code in ids])
    if archived or removed_prices:
        bump_revision(db, 'catalog')


def catalog(include_archived=False):
    with connect() as db:
        query = ('SELECT h.*,m.source,m.observed_on,a.id AS archived_id FROM hardware h '
                 'LEFT JOIN hardware_metadata m ON h.id=m.id LEFT JOIN hardware_archive a ON h.id=a.id ')
        if not include_archived:
            query += 'WHERE a.id IS NULL '
        return [dict(id=r['id'], category=r['category'], name=r['name'], price=r['price'],
                     price_source=r['source'], price_date=r['observed_on'], archived=bool(r['archived_id']),
                     **json.loads(r['specs'])) for r in db.execute(query+'ORDER BY h.id')]


def revision(name):
    try:
        with connect() as db:
            return db.execute('SELECT value FROM revisions WHERE name=?', (name,)).fetchone()[0]
    except sqlite3.OperationalError:
        initialize()
        with connect() as db:
            return db.execute('SELECT value FROM revisions WHERE name=?', (name,)).fetchone()[0]


def bump_revision(db, name):
    db.execute('UPDATE revisions SET value=value+1 WHERE name=?', (name,))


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


# Serialize replies and deletion for the same conversation in this process.
_session_locks = WeakValueDictionary()
_session_locks_guard = Lock()


def session_lock(session_id):
    with _session_locks_guard:
        lock = _session_locks.get(session_id)
        if lock is None:
            lock = Lock()
            _session_locks[session_id] = lock
        return lock


def delete_session(session_id):
    """Delete exclusively the selected conversation and its persisted Agent memory."""
    with session_lock(session_id), connect() as db:
        checkpoint_exists = CHECKPOINT_DB.is_file()
        if checkpoint_exists:
            db.execute('ATTACH DATABASE ? AS agent_memory', (str(CHECKPOINT_DB.resolve()),))
        db.execute('BEGIN IMMEDIATE')
        if not db.execute('SELECT 1 FROM sessions WHERE id=?', (session_id,)).fetchone():
            return False
        for table in ('messages', 'builds', 'clarifications'):
            db.execute(f'DELETE FROM {table} WHERE session_id=?', (session_id,))
        if checkpoint_exists:
            # Same SQLite transaction as the business tables; missing tables are
            # expected if this runtime has never used the actual Agent.
            tables = {row['name'] for row in db.execute("SELECT name FROM agent_memory.sqlite_master WHERE type='table'")}
            for table in ('checkpoints', 'writes'):
                if table in tables:
                    db.execute(f'DELETE FROM agent_memory.{table} WHERE thread_id=?', (session_id,))
        db.execute('DELETE FROM sessions WHERE id=?', (session_id,))
        return True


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
    parts = {part['id']: part for part in catalog(include_archived=True)}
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


def clarification(session_id):
    with connect() as db:
        row = db.execute('SELECT state FROM clarifications WHERE session_id=?', (session_id,)).fetchone()
        return json.loads(row['state']) if row else None


def save_clarification(session_id, state):
    with connect() as db:
        if state is None:
            db.execute('DELETE FROM clarifications WHERE session_id=?', (session_id,))
        else:
            db.execute('INSERT INTO clarifications VALUES (?,?) ON CONFLICT(session_id) DO UPDATE SET state=excluded.state',
                       (session_id, json.dumps(state, ensure_ascii=False)))


def add_message(session_id, role, content, trace=None, mode='', workflow=None, telemetry=None):
    with connect() as db:
        if role == 'user':
            first = db.execute('SELECT 1 FROM messages WHERE session_id=? LIMIT 1', (session_id,)).fetchone()
            if not first:
                db.execute('UPDATE sessions SET title=? WHERE id=?', (content[:22], session_id))
        db.execute('INSERT INTO messages(session_id,role,content,created,trace,mode,workflow,telemetry) VALUES (?,?,?,?,?,?,?,?)',
                   (session_id, role, content, now(), json.dumps(trace or [], ensure_ascii=False), mode,
                    json.dumps(workflow or [], ensure_ascii=False), json.dumps(telemetry or {}, ensure_ascii=False)))
        db.execute('UPDATE sessions SET updated=? WHERE id=?', (now(), session_id))


def history(session_id):
    with connect() as db:
        return [dict(row) | {'trace': json.loads(row['trace']), 'workflow': json.loads(row['workflow']), 'telemetry': json.loads(row['telemetry'])} for row in db.execute(
            'SELECT * FROM messages WHERE session_id=? ORDER BY id', (session_id,))]


def monitor_runs(session_id=None, limit=200):
    where = ' AND m.session_id=?' if session_id else ''
    args = (session_id, limit) if session_id else (limit,)
    with connect() as db:
        rows = db.execute('SELECT m.id,m.session_id,s.title,m.created,m.mode,m.trace,m.workflow,m.telemetry FROM messages m JOIN sessions s ON s.id=m.session_id WHERE m.role=\'assistant\''+where+' ORDER BY m.id DESC LIMIT ?', args)
        return [dict(row) | {'trace':json.loads(row['trace']), 'workflow':json.loads(row['workflow']), 'telemetry':json.loads(row['telemetry'])} for row in rows]


def save_builds(session_id, data, expected_revision=None, source_build=None, expected_profile=None):
    build_id = uuid4().hex[:12]
    with connect() as db:
        if expected_revision is not None:
            db.execute('BEGIN IMMEDIATE')
            if db.execute("SELECT value FROM revisions WHERE name='catalog'").fetchone()[0] != expected_revision:
                raise ValueError('目录价格已更新，请重新预览。')
            latest=db.execute('SELECT id FROM builds WHERE session_id=? ORDER BY rowid DESC LIMIT 1',(session_id,)).fetchone()
            if (latest['id'] if latest else None)!=source_build:
                raise ValueError('当前配置已变化，请重新预览最新方案。')
            saved=db.execute('SELECT profile FROM sessions WHERE id=?',(session_id,)).fetchone()
            current=json.loads(saved['profile'])
            if any(current.get(key)!=value for key,value in expected_profile.items()):
                raise ValueError('用户画像已变化，请重新生成方案后编辑。')
        db.execute('INSERT INTO builds VALUES (?,?,?,?)',
                   (build_id, session_id, now(), json.dumps(data, ensure_ascii=False)))
    return build_id


def build_history(session_id):
    with connect() as db:
        builds = [dict(row) | {'data': json.loads(row['data'])} for row in db.execute(
            'SELECT * FROM builds WHERE session_id=? ORDER BY rowid DESC', (session_id,))]
    legacy_titles = {'gaming': '游戏性能优先', 'balanced': '游戏与剪辑均衡'}
    for build in builds:
        for plan in build['data'].get('plans', []):
            strategy = plan['strategy']
            if strategy in legacy_titles and plan.get('title') == legacy_titles[strategy]:
                plan['title'] = STRATEGIES[strategy]
    return builds
