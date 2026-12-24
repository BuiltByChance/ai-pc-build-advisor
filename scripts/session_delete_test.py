"""Exercise session deletion and persistent Agent checkpoints in a temporary runtime."""
import os
import subprocess
import sys
import tempfile


def verify():
    import sqlite3

    from langgraph.checkpoint.sqlite import SqliteSaver

    from config.settings import CHECKPOINT_DB
    from services import database as db

    db.initialize()
    deleted = db.create_session('待删除会话')
    retained = db.create_session('保留会话')
    for session_id in (deleted, retained):
        db.add_message(session_id, 'user', '5000 元预算')
        db.add_message(session_id, 'assistant', '已保存')
        db.save_builds(session_id, {'plans': []})
        db.save_clarification(session_id, {'missing': ['usage']})

    with SqliteSaver.from_conn_string(str(CHECKPOINT_DB)) as saver:
        saver.setup()
    with sqlite3.connect(CHECKPOINT_DB) as connection:
        for session_id in (deleted, retained):
            connection.execute("INSERT INTO checkpoints(thread_id,checkpoint_id) VALUES (?,?)",
                               (session_id, 'checkpoint'))
            connection.execute("""INSERT INTO writes(thread_id,checkpoint_id,task_id,idx,channel,value)
                                  VALUES (?,?,?,?,?,?)""",
                               (session_id, 'checkpoint', 'task', 0, 'messages', b'memory'))

    assert db.delete_session(deleted)
    assert not db.delete_session(deleted)
    assert [row['id'] for row in db.list_sessions()] == [retained]
    assert db.history(deleted) == []
    assert db.build_history(deleted) == []
    assert db.clarification(deleted) is None
    assert len(db.history(retained)) == 2
    assert len(db.build_history(retained)) == 1
    assert db.clarification(retained) == {'missing': ['usage']}
    with sqlite3.connect(CHECKPOINT_DB) as connection:
        for table in ('checkpoints', 'writes'):
            assert connection.execute(f'SELECT thread_id FROM {table}').fetchall() == [(retained,)]
    assert db.delete_session(retained)
    assert db.list_sessions() == []
    fresh = db.create_session()
    assert fresh not in (deleted, retained) and not db.history(fresh)
    print('通过：删除目标会话、关联数据及 Agent 检查点，保留其他会话，支持重复删除与重新开始。')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='pc-advisor-session-delete-') as path:
        env = os.environ | {'PC_ADVISOR_RUNTIME': path}
        subprocess.run([sys.executable, '-c', 'from scripts.session_delete_test import verify; verify()'],
                       env=env, check=True)
