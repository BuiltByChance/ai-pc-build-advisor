"""由教师项目 config/llm_factory.py 改造。"""
from functools import lru_cache
import os

from langchain_openai import ChatOpenAI, OpenAIEmbeddings

from config import settings
from rag.local_embeddings import ChineseNgramEmbeddings


@lru_cache(maxsize=1)
def get_chat_model():
    config = settings.model_settings()
    if config is None:
        raise RuntimeError('未配置可用的大模型，请设置 .env 或使用本地演示模式。')
    return ChatOpenAI(**config, temperature=0.2, timeout=65, max_retries=0)


def preferred_embedding_mode():
    mode = os.getenv('EMBEDDING_MODE', 'auto').lower()
    return 'dashscope' if mode == 'dashscope' or (mode == 'auto' and os.getenv('DASHSCOPE_API_KEY')) else 'local'


@lru_cache(maxsize=2)
def get_embeddings_model(mode=None):
    mode = mode or preferred_embedding_mode()
    if mode == 'dashscope':
        return OpenAIEmbeddings(
            api_key=os.getenv('DASHSCOPE_API_KEY'),
            base_url=os.getenv('DASHSCOPE_BASE_URL') or 'https://dashscope.aliyuncs.com/compatible-mode/v1',
            model=os.getenv('DASHSCOPE_EMB_MODEL') or 'text-embedding-v4',
            check_embedding_ctx_length=False,
            chunk_size=6,
            request_timeout=24,
            max_retries=0,
        )
    return ChineseNgramEmbeddings()
