import argparse
import json

from services.rag_evaluation import evaluate_rag

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='评估 30 道标注问题的真实 RAG 召回结果')
    parser.add_argument('--mode', choices=['local', 'dashscope'], default='local')
    result = evaluate_rag(parser.parse_args().mode)
    print(json.dumps({key: value for key, value in result.items() if key != 'details'}, ensure_ascii=False, indent=2))
