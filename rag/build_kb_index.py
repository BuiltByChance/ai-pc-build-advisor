"""沿用教师项目的加载、切分、Embedding、Chroma 持久化流程。"""
import hashlib
import os
from pathlib import Path

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_chroma import Chroma

from config.llm_factory import get_embeddings_model
from config.settings import KB_SOURCE_DIR, PERSIST_DIRECTORY


def build_and_save_index():
    files = sorted(KB_SOURCE_DIR.glob('*.md'))
    if not files:
        raise RuntimeError('知识库没有 Markdown 文档')
    signature = hashlib.sha256()
    signature.update(os.getenv('EMBEDDING_MODE', 'local').encode())
    signature.update(os.getenv('DASHSCOPE_EMB_MODEL', 'text-embedding-v4').encode())
    docs = []
    for path in files:
        content = path.read_text(encoding='utf-8')
        signature.update(path.name.encode() + content.encode())
        docs.append(Document(page_content=content, metadata={'source': path.name}))
    collection = 'kb_' + signature.hexdigest()[:20]
    vector_db = Chroma(collection_name=collection, persist_directory=str(PERSIST_DIRECTORY),
                       embedding_function=get_embeddings_model())
    splitter = RecursiveCharacterTextSplitter(chunk_size=420, chunk_overlap=65,
                                              separators=['\n## ', '\n\n', '\n', '。', ' ', ''])
    chunks = splitter.split_documents(docs)
    ids = [hashlib.sha256((d.metadata['source'] + str(i) + d.page_content).encode()).hexdigest()
           for i, d in enumerate(chunks)]
    existing = set(vector_db.get()['ids'])
    missing = [(d, i) for d, i in zip(chunks, ids) if i not in existing]
    if missing:
        vector_db.add_documents([d for d, _ in missing], ids=[i for _, i in missing])
    return vector_db


if __name__ == '__main__':
    db = build_and_save_index()
    print(f'知识库构建成功：{len(db.get()["ids"])} 个文本块，目录 {PERSIST_DIRECTORY}')
