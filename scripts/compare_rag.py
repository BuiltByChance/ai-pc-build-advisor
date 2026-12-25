"""Compare a historical bundled corpus and the current one using identical questions."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile
from datetime import date


ROOT = Path(__file__).resolve().parents[1]
BASELINE = '9212a224d6f29ade173f0e55f7494d4d3149ba90'
MEASURE = '''
import json,sys
from pathlib import Path
from services import database, knowledge_admin
from services.rag_evaluation import evaluate_rag
from rag.build_kb_index import load_chunks
knowledge_admin.KB_SOURCE_DIR = database.KB_SOURCE_DIR = Path(sys.argv[1])
database.initialize()
result = evaluate_rag(sys.argv[2])
if result['fallback']:
    raise RuntimeError('Embedding unavailable: cannot compare methods with fallback')
chunks = load_chunks()
result.update(documents=len(knowledge_admin.active_documents()), chunks=len(chunks),
              referenced_chunks=sum(bool(d.metadata.get('references')) for d in chunks),
              text_characters=sum(len(d.page_content) for d in chunks))
Path(sys.argv[3]).write_text(json.dumps(result, ensure_ascii=False), encoding='utf8')
'''


def measure(corpus, runtime, mode, output):
    env = os.environ | {'PC_ADVISOR_RUNTIME': str(runtime), 'EMBEDDING_MODE': mode}
    subprocess.run([sys.executable, '-c', MEASURE, str(corpus), mode, str(output)], cwd=ROOT, env=env, check=True)
    return json.loads(output.read_text(encoding='utf-8'))


def subgroup(result, first, last):
    summary = []
    for metric in result['metrics']:
        rows = [row for row in result['details'] if row['method'] == metric['method'] and first <= int(row['id'][1:]) <= last]
        summary.append({'method': metric['method']} | {key: round(sum(row[key] for row in rows) / len(rows), 4)
                                                      for key in ('hit', 'recall', 'precision', 'mrr')})
    return summary


def main():
    parser = argparse.ArgumentParser(description='用同一套题目对历史与当前知识库进行检索对比')
    parser.add_argument('--before-ref', default=BASELINE)
    parser.add_argument('--mode', choices=['local', 'dashscope'], default='dashscope')
    parser.add_argument('--output', type=Path, default=ROOT / 'data' / 'rag_evaluation_comparison.json')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='pc-rag-comparison-') as directory:
        temp = Path(directory)
        old = temp / 'baseline'
        old.mkdir()
        archive = subprocess.check_output(['git', 'archive', '--format=zip', args.before_ref, 'data/kb'], cwd=ROOT)
        with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
            for item in bundle.infolist():
                if not item.is_dir() and item.filename.endswith('.md'):
                    (old / Path(item.filename).name).write_bytes(bundle.read(item))
        before = measure(old, temp / 'before-runtime', args.mode, temp / 'before.json')
        after = measure(ROOT / 'data' / 'kb', temp / 'after-runtime', args.mode, temp / 'after.json')
    assert before['questions'] == after['questions'] == 60 and before['k'] == after['k']
    for result in (before, after):
        result['subgroups'] = {'基础30题': subgroup(result, 1, 30), '扩展30题': subgroup(result, 31, 60)}
    questions = json.loads((ROOT / 'data' / 'rag_evaluation.json').read_text(encoding='utf-8'))
    canonical_questions = json.dumps(questions, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    report = {'date': date.today().isoformat(), 'before_ref': args.before_ref, 'mode': args.mode,
              'questions_sha256': hashlib.sha256(canonical_questions).hexdigest(),
              'questions_hash_format': 'canonical-json-utf8',
              'methodology': '固定60题、相同人工文档标注、相同嵌入模型、Top-4检索和RRF参数。新增主题原目录可能无对应文档；单独报告原30题和扩展30题。',
              'before': before, 'after': after}
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({key: {k: report[key][k] for k in ('documents', 'chunks', 'metrics', 'subgroups')}
                      for key in ('before', 'after')}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
