"""沿用老师的命令行入口，网页入口为 app.py。"""
import argparse

from config.settings import model_settings
from services import database
from services.advisor import answer


def main():
    parser = argparse.ArgumentParser(description='AI 电脑装机顾问 CLI')
    parser.add_argument('--session', default='cli')
    parser.add_argument('--offline', action='store_true', help='本地规则演示模式')
    args = parser.parse_args()
    database.initialize()
    session = database.create_session('命令行咨询', args.session)
    mode = 'offline' if args.offline or not model_settings() else 'agent'
    print(f'AI 装机顾问 | {mode} | 会话 {session}，输入 exit 退出')
    while True:
        question = input('用户：').strip()
        if question.lower() in ('exit', 'q'):
            break
        if not question:
            continue
        text, events, actual = answer(session, question, mode)
        print(f'[{actual}] {text}')
        print('工具调用：' + ' → '.join(e['name'] for e in events))


if __name__ == '__main__':
    main()
