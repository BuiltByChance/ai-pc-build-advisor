"""V2：按 Markdown 小节切分、生成稳定引用 ID，持久化语义或本地向量。"""
import hashlib
import os
import re
from functools import lru_cache

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_chroma import Chroma

from config.llm_factory import get_embeddings_model, preferred_embedding_mode
from config.settings import PERSIST_DIRECTORY
from services.database import revision
from services.knowledge_admin import active_documents


def load_chunks(version=None):
    return _load_chunks(revision('knowledge') if version is None else version)


@lru_cache(maxsize=4)
def _load_chunks(version):
    chunks = []
    splitter = RecursiveCharacterTextSplitter(chunk_size=420, chunk_overlap=65,
                                              separators=['\n\n', '\n', '。', ' ', ''])
    docs = active_documents()
    if not docs:
        raise RuntimeError('知识库没有 Markdown 文档')
    for doc in docs:
        content = doc['content']
        title = next((line[2:].strip() for line in content.splitlines() if line.startswith('# ')), doc['filename'])
        sections = re.split(r'(?m)^##\s+', content)
        for index, section in enumerate(sections):
            if index == 0:
                body = '\n'.join(line for line in section.splitlines() if not line.startswith('# ')).strip()
                heading = title
            else:
                heading, _, body = section.partition('\n')
            # Keep bibliographic URLs attached to every passage without letting
            # long link paths contribute unrelated keywords or embedding tokens.
            reference_lines = [line.strip() for line in body.splitlines() if line.strip().startswith('资料依据：')]
            references = '\n'.join(line.removeprefix('资料依据：').strip() for line in reference_lines)
            body = '\n'.join(line for line in body.splitlines() if not line.strip().startswith('资料依据：'))
            if not body.strip():
                continue
            for chunk_no, text in enumerate(splitter.split_text(body.strip()), 1):
                citation = f'{doc["id"]}-{index:02d}-{chunk_no:02d}'
                chunks.append(Document(page_content=f'{title}\n{heading}\n{text}', metadata={
                    'source': doc['filename'], 'title': title, 'section': heading.strip(), 'citation': citation,
                    'references': references}))
    return chunks


def build_and_save_index(mode=None, version=None):
    mode = mode or preferred_embedding_mode()
    chunks = load_chunks(version)
    signature = hashlib.sha256(f'v3-sourced-section-chunks:{mode}'.encode())
    if mode == 'dashscope':
        signature.update((os.getenv('DASHSCOPE_EMB_MODEL') or 'text-embedding-v4').encode())
        signature.update((os.getenv('DASHSCOPE_BASE_URL') or 'https://dashscope.aliyuncs.com/compatible-mode/v1').encode())
    for d in chunks:
        signature.update((d.metadata['source'] + d.metadata['citation'] + d.page_content + d.metadata['references']).encode())
    collection = 'kb2_' + signature.hexdigest()[:20]
    vector_db = Chroma(collection_name=collection, persist_directory=str(PERSIST_DIRECTORY),
                       embedding_function=get_embeddings_model(mode), collection_metadata={'hnsw:space': 'cosine'})
    ids = [d.metadata['citation'] for d in chunks]
    existing = set(vector_db.get(include=[])['ids'])
    missing = [(d, i) for d, i in zip(chunks, ids) if i not in existing]
    if missing:
        vector_db.add_documents([d for d, _ in missing], ids=[i for _, i in missing])
    return vector_db


if __name__ == '__main__':
    from services.rag_service import warm_index
    info = warm_index()
    print(f'知识库已就绪：{info["documents"]} 篇，{info["chunks"]} 个文本块，模式 {info["embedding"]}')
