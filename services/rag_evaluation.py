"""基于固定相关文档标注，对三种真实召回方法进行可复现评估。"""
import json
from functools import lru_cache
from time import perf_counter

from config.settings import ROOT
from config.llm_factory import get_embeddings_model, preferred_embedding_mode
from services.rag_service import _index, _label, lexical_rank, rank_fusion, diverse_top
from services.database import revision


def sample_questions():
    return json.loads((ROOT / 'data' / 'rag_evaluation.json').read_text(encoding='utf-8'))


def evaluate_rag(mode=None):
    return _evaluate(mode or preferred_embedding_mode(), revision('knowledge'))


@lru_cache(maxsize=2)
def _evaluate(mode, version):
    start = perf_counter()
    questions = sample_questions()
    fallback = False
    def vectors_for(actual):
        index = _index(actual, version)
        # 一次批量嵌入，与 OpenAIEmbeddings.embed_query 使用相同模型和编码接口。
        vectors = get_embeddings_model(actual).embed_documents([q['question'] for q in questions])
        return [[d.metadata['citation'] for d in index.similarity_search_by_vector(vector, k=10)] for vector in vectors]
    try:
        vectors = vectors_for(mode)
    except Exception:
        if mode == 'local':
            raise
        fallback = True
        mode = 'local'
        vectors = vectors_for(mode)
    details = []
    metrics = {}
    for question, vector in zip(questions, vectors):
        lexical = lexical_rank(question['question'], version)
        fused, *_ = rank_fusion(vector, lexical)
        for name, candidates in [('关键词', lexical), ('向量', vector), ('混合 RRF', fused)]:
            retrieved = diverse_top(candidates, version=version)
            # 同一来源的多个段落不重复计算文档召回率 / 精确率。
            sources = list(dict.fromkeys(citation.split('-')[0] for citation in retrieved))
            expected = set(question['expected'])
            relevant = set(sources) & expected
            first = next((i for i, source in enumerate(sources, 1) if source in expected), 0)
            measures = {'hit': float(bool(relevant)), 'recall': len(relevant) / len(expected),
                        'precision': len(relevant) / max(1, len(sources)), 'mrr': 1 / first if first else 0.0}
            totals = metrics.setdefault(name, {k: 0.0 for k in measures})
            for k, v in measures.items():
                totals[k] += v
            details.append({'id': question['id'], 'question': question['question'], 'method': name,
                            'expected_sources': sorted(expected), 'retrieved_sources': sources,
                            'retrieved_citations': retrieved, **measures})
    aggregate = [{'method': name, **{k: round(v / len(questions), 4) for k, v in totals.items()}} for name, totals in metrics.items()]
    return {'questions': len(questions), 'k': 4, 'embedding': _label(mode), 'mode': mode, 'fallback': fallback,
            'duration_ms': round((perf_counter() - start) * 1000), 'metrics': aggregate, 'details': details, 'revision': version,
            'definition': 'Top-4 知识块，按唯一来源计算命中率、召回率、精确率、首个相关来源的倒数排名 MRR；标注为课程人工相关来源。'}
