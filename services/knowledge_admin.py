"""Managed RAG documents: bundled Markdown plus SQLite overlays and text/PDF uploads."""
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from pypdf import PdfReader

from config.settings import KB_SOURCE_DIR
from services import database as db

MAX_BYTES = 3_000_000
MAX_CHARS = 80_000


def documents():
    # The baseline remains in version control; changes are explicit runtime overlays.
    db.revision('knowledge')
    with db.connect() as conn:
        return _documents(conn)


def _documents(conn):
    docs = {p.stem.split('-')[0]: {'id':p.stem.split('-')[0], 'filename':p.name,
            'content':p.read_text(encoding='utf-8'), 'enabled':True, 'updated':'内置', 'builtin':True}
            for p in sorted(KB_SOURCE_DIR.glob('*.md'))}
    for row in conn.execute('SELECT * FROM knowledge_overlays ORDER BY id'):
        item=dict(row); item['builtin']=item['id'] in docs; item['enabled']=bool(item['enabled']); docs[item['id']]=item
    return list(docs.values())


def active_documents():
    return [doc for doc in documents() if doc['enabled']]


def validate_text(content):
    content=content.strip()
    if not content or len(content)>MAX_CHARS:
        raise ValueError(f'知识文档需包含 1–{MAX_CHARS:,} 字符的可提取文本。')
    if not any(line.strip() and not line.startswith('# ') and not line.startswith('## ') for line in content.splitlines()):
        raise ValueError('知识文档需要正文内容。')
    return content


def upload_document(filename, content):
    safe=Path(filename.replace('\\','/')).name
    if not safe or len(safe)>120 or len(content)>MAX_BYTES:
        raise ValueError('文件名不超过 120 字符，单个文件最大 3 MB。')
    suffix=Path(safe).suffix.lower()
    if suffix in ('.md','.txt'):
        try:
            text=content.decode('utf-8-sig')
        except UnicodeDecodeError as error:
            raise ValueError('Markdown/TXT 请使用 UTF-8 编码。') from error
    elif suffix=='.pdf':
        try:
            reader=PdfReader(BytesIO(content))
            if reader.is_encrypted or len(reader.pages)>100:
                raise ValueError('PDF 须未加密且最多 100 页。')
            text='\n\n'.join(f'## 第 {index} 页\n{page.extract_text() or ""}' for index,page in enumerate(reader.pages,1))
        except ValueError:
            raise
        except Exception as error:
            raise ValueError('无法提取 PDF 文本，请上传可复制文字的 PDF。') from error
        if not any(line.strip() and not line.startswith('## ') for line in text.splitlines()):
            raise ValueError('PDF 没有可提取文字，请先进行 OCR。')
    else:
        raise ValueError('支持 Markdown、TXT 和含文字的 PDF。')
    code='U'+uuid4().hex[:10]
    text=validate_text(text)
    with db.connect() as conn:
        conn.execute('INSERT INTO knowledge_overlays VALUES (?,?,?,?,?)',(code,f'{code}-{safe}',text,1,db.now()))
        db.bump_revision(conn,'knowledge')
    return code


def update_document(code, content, enabled=True):
    text=validate_text(content)
    with db.connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        docs={d['id']:d for d in _documents(conn)}
        if code not in docs:
            raise ValueError('知识文档不存在。')
        selected=docs[code]
        if not enabled and not any(d['enabled'] for k,d in docs.items() if k!=code):
            raise ValueError('至少保留一篇启用的知识文档。')
        if selected['content']==text and selected['enabled']==enabled:
            return
        conn.execute('INSERT INTO knowledge_overlays VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET content=excluded.content,enabled=excluded.enabled,updated=excluded.updated',
                     (code,selected['filename'],text,int(enabled),db.now()))
        db.bump_revision(conn,'knowledge')


def remove_document(code):
    """Remove uploaded documents; built-in documents can be disabled and restored."""
    with db.connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        docs={d['id']:d for d in _documents(conn)}
        item=docs.get(code)
        if not item:
            raise ValueError('知识文档不存在。')
        if item['enabled'] and not any(d['enabled'] for k,d in docs.items() if k!=code):
            raise ValueError('至少保留一篇启用的知识文档。')
        if item['builtin']:
            if not item['enabled']:
                return
            conn.execute('INSERT INTO knowledge_overlays VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET enabled=0,updated=excluded.updated',
                         (code,item['filename'],item['content'],0,db.now()))
        else:
            conn.execute('DELETE FROM knowledge_overlays WHERE id=?',(code,))
        db.bump_revision(conn,'knowledge')


def restore_document(code):
    if code not in {d['id'] for d in documents() if d['builtin']}:
        raise ValueError('仅内置文档可以恢复原始版本。')
    with db.connect() as conn:
        if conn.execute('DELETE FROM knowledge_overlays WHERE id=?',(code,)).rowcount:
            db.bump_revision(conn,'knowledge')
