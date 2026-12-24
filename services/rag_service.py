"""混合 RAG：Chroma 语义向量候选 + 本地中文 n-gram 关键词排序 + RRF。"""
import math
import os
import re
from collections import Counter
from functools import lru_cache

from config.llm_factory import preferred_embedding_mode
from rag.build_kb_index import build_and_save_index, load_chunks
from services.database import revision


def tokenize(text):
    words = re.findall(r'[a-z0-9]+|[\u4e00-\u9fff]+', text.lower())
    terms = []
    for word in words:
        if re.search(r'[\u4e00-\u9fff]', word):
            terms.extend(word[i:i+2] for i in range(len(word)-1))
            terms.extend(word)
        else:
            terms.append(word)
    return Counter(terms)


@lru_cache(maxsize=4)
def lexical_corpus(version):
    chunks = load_chunks(version)
    terms = [tokenize(doc.page_content) for doc in chunks]
    frequency = Counter(term for counter in terms for term in counter)
    return chunks, terms, frequency


def lexical_rank(question, version=None):
    version = revision('knowledge') if version is None else version
    chunks, terms, frequency = lexical_corpus(version)
    query = tokenize(question)
    def score(counter):
        return sum((1 + math.log(counter[term])) * math.log(1 + len(chunks) / (1 + frequency[term]))
                   * (1.5 if len(term) > 1 else .48) for term in query if counter[term])
    ranked = sorted(zip(chunks, terms), key=lambda row: score(row[1]), reverse=True)
    return [doc.metadata['citation'] for doc, counts in ranked[:10] if score(counts) > 0]


def _index(mode, version=None):
    return _versioned_index(mode, revision('knowledge') if version is None else version)


@lru_cache(maxsize=4)
def _versioned_index(mode, version):
    return build_and_save_index(mode, version)


def _label(mode):
    return (os.getenv('DASHSCOPE_EMB_MODEL') or 'text-embedding-v4') if mode == 'dashscope' else '本地中文 n-gram'


def _vector_rank(question, mode, version):
    retriever = _index(mode, version).as_retriever(search_kwargs={'k': min(10, len(load_chunks(version)))})
    return [doc.metadata['citation'] for doc in retriever.invoke(question)]


def rank_fusion(vector, lexical):
    vector_positions = {citation: rank for rank, citation in enumerate(vector, 1)}
    lexical_positions = {citation: rank for rank, citation in enumerate(lexical, 1)}
    def fusion(citation):
        return ((.64 / (8 + vector_positions[citation])) if citation in vector_positions else 0) + ((.36 / (8 + lexical_positions[citation])) if citation in lexical_positions else 0)
    ranked = sorted(set(vector + lexical), key=lambda citation: (-fusion(citation), citation))
    return ranked, vector_positions, lexical_positions, fusion


def diverse_top(ranked, limit=4, version=None):
    docs = {d.metadata['citation']: d for d in load_chunks(version)}
    per_source = Counter()
    results = []
    for citation in ranked:
        source = docs[citation].metadata['source']
        if per_source[source] < 2:
            results.append(citation)
            per_source[source] += 1
        if len(results) == limit:
            break
    return results


def warm_index(mode=None):
    version = revision('knowledge')
    actual = mode or preferred_embedding_mode()
    fallback = False
    try:
        _index(actual, version)
        _vector_rank('CPU 主板 兼容性', actual, version)
    except Exception:
        if actual == 'local':
            raise
        actual, fallback = 'local', True
        _index(actual, version)
    chunks = load_chunks(version)
    return {'embedding': _label(actual), 'mode': actual, 'fallback': fallback,
            'documents': len({d.metadata['source'] for d in chunks}), 'chunks': len(chunks), 'revision': version}


@lru_cache(maxsize=100)
def _cached_retrieval(question, mode, version):
    actual = mode
    fallback = False
    try:
        vector = _vector_rank(question, actual, version)
    except Exception:
        if actual == 'local':
            raise
        actual, fallback = 'local', True
        vector = _vector_rank(question, actual, version)
    lexical = lexical_rank(question, version)
    docs = {d.metadata['citation']: d for d in load_chunks(version)}
    ranked, vector_positions, lexical_positions, fusion = rank_fusion(vector, lexical)
    results = []
    for citation in diverse_top(ranked, version=version):
        doc = docs[citation]
        results.append(doc.metadata | {'content': doc.page_content, 'embedding': _label(actual), 'mode': actual,
                       'fallback': fallback, 'vector_rank': vector_positions.get(citation),
                       'keyword_rank': lexical_positions.get(citation), 'fusion_score': round(fusion(citation), 4)})
    return results


def retrieve_hardware_knowledge(question: str, mode=None) -> list[dict]:
    return _cached_retrieval(question.strip()[:600], mode or preferred_embedding_mode(), revision('knowledge'))
