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


def get_embeddings_model():
    if os.getenv('EMBEDDING_MODE', 'local') == 'dashscope':
        return OpenAIEmbeddings(
            api_key=os.getenv('DASHSCOPE_API_KEY'),
            base_url=os.getenv('DASHSCOPE_BASE_URL') or 'https://dashscope.aliyuncs.com/compatible-mode/v1',
            model=os.getenv('DASHSCOPE_EMB_MODEL') or 'text-embedding-v4',
            check_embedding_ctx_length=False,
        )
    return ChineseNgramEmbeddings()
