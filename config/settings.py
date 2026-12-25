"""沿用教师项目的环境配置方式，所有路径基于项目根目录。"""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / '.env')
RUNTIME = Path(os.getenv('PC_ADVISOR_RUNTIME', str(ROOT / 'data' / 'runtime')))
RUNTIME.mkdir(parents=True, exist_ok=True)
DATABASE = RUNTIME / 'advisor.db'
CHECKPOINT_DB = RUNTIME / 'agent_checkpoints.db'
KB_SOURCE_DIR = ROOT / 'data' / 'kb'
CATALOG_PATH = ROOT / 'data' / 'hardware.csv'
REAL_CATALOG_DIR = ROOT / 'data' / 'real_catalog'
USE_REAL_CATALOG = os.getenv('PC_ADVISOR_BASELINE_CATALOG') != '1'
USE_EXPANDED_CATALOG = USE_REAL_CATALOG and os.getenv('PC_ADVISOR_EXPANDED_CATALOG') != '0'
PERSIST_DIRECTORY = RUNTIME / 'vector_db'
PRICE_LABEL = ('目录参考价 · 美国零售市场及厂商标价按汇率换算 · 非中国大陆实时电商报价' if USE_EXPANDED_CATALOG else
               '目录参考价 · 美国零售价按汇率换算及课程参考价 · 非中国大陆实时电商报价')
VERSION = '3.1.0'
CATALOG_VERSION = ('2026-W51 · 扩展真实目录（OpenDB + Blender）' if USE_EXPANDED_CATALOG else
                   '2026-W51 · 真实硬件数据快照' if USE_REAL_CATALOG else '2026-12-24 · 基础课堂参考目录')


def provider_name():
    provider = os.getenv('PROVIDER', 'auto').lower()
    if provider == 'auto':
        if os.getenv('DASHSCOPE_API_KEY'):
            return 'dashscope'
        if os.getenv('DEEPSEEK_API_KEY'):
            return 'deepseek'
        return 'offline'
    return provider


def model_settings():
    provider = provider_name()
    options = {
        'dashscope': ('DASHSCOPE', 'https://dashscope.aliyuncs.com/compatible-mode/v1', 'qwen-plus'),
        'deepseek': ('DEEPSEEK', 'https://api.deepseek.com', 'deepseek-chat'),
        'ollama': ('OLLAMA', 'http://localhost:11434/v1', 'qwen2.5:7b'),
        'openai': ('OPENAI', 'https://api.openai.com/v1', 'gpt-4o-mini'),
    }
    if provider not in options:
        return None
    prefix, url, model = options[provider]
    key = os.getenv(f'{prefix}_API_KEY') or ('ollama' if provider == 'ollama' else '')
    if not key:
        return None
    return {'api_key': key, 'base_url': os.getenv(f'{prefix}_BASE_URL') or url,
            'model': os.getenv(f'{prefix}_MODEL') or model}
