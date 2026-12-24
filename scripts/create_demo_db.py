"""沿用老师的 SQLite 初始化入口。重复执行保留会话和配置历史。"""
from services.database import initialize, catalog

if __name__ == '__main__':
    initialize()
    print(f'硬件数据库已就绪，共 {len(catalog())} 款演示配件。')
