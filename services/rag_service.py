"""教师项目 services/rag_service.py 的硬件检索版本。"""
from functools import lru_cache

from rag.build_kb_index import build_and_save_index


@lru_cache(maxsize=1)
def _get_retriever():
    return build_and_save_index().as_retriever(search_kwargs={'k': 3})


def retrieve_hardware_knowledge(question: str) -> list[dict]:
    docs = _get_retriever().invoke(question)
    return [{'source': doc.metadata['source'], 'content': doc.page_content} for doc in docs]
