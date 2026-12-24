"""V2：按 Markdown 小节切分、生成稳定引用 ID，持久化语义或本地向量。"""
import hashlib
import os
import re
from functools import lru_cache

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_chroma import Chroma

from config.llm_factory import get_embeddings_model, preferred_embedding_mode
from config.settings import KB_SOURCE_DIR, PERSIST_DIRECTORY


@lru_cache(maxsize=1)
def load_chunks():
    chunks = []
    splitter = RecursiveCharacterTextSplitter(chunk_size=420, chunk_overlap=65,
                                              separators=['\n\n', '\n', '。', ' ', ''])
    files = sorted(KB_SOURCE_DIR.glob('*.md'))
    if not files:
        raise RuntimeError('知识库没有 Markdown 文档')
    for path in files:
        content = path.read_text(encoding='utf-8')
        title = next((line[2:].strip() for line in content.splitlines() if line.startswith('# ')), path.stem)
        sections = re.split(r'(?m)^##\s+', content)
        for index, section in enumerate(sections):
            if index == 0:
                body = '\n'.join(line for line in section.splitlines() if not line.startswith('# ')).strip()
                heading = title
            else:
                heading, _, body = section.partition('\n')
            if not body.strip():
                continue
            for chunk_no, text in enumerate(splitter.split_text(body.strip()), 1):
                citation = f'{path.stem.split("-")[0]}-{index:02d}-{chunk_no:02d}'
                chunks.append(Document(page_content=f'{title}\n{heading}\n{text}', metadata={
                    'source': path.name, 'title': title, 'section': heading.strip(), 'citation': citation}))
    return chunks


def build_and_save_index(mode=None):
    mode = mode or preferred_embedding_mode()
    chunks = load_chunks()
    signature = hashlib.sha256(f'v2-section-chunks:{mode}'.encode())
    if mode == 'dashscope':
        signature.update((os.getenv('DASHSCOPE_EMB_MODEL') or 'text-embedding-v4').encode())
        signature.update((os.getenv('DASHSCOPE_BASE_URL') or 'https://dashscope.aliyuncs.com/compatible-mode/v1').encode())
    for d in chunks:
        signature.update((d.metadata['source'] + d.metadata['citation'] + d.page_content).encode())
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
