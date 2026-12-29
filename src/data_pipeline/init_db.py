"""初始化运行时 SQLite 数据库表结构（仅建表，不写入示例数据）。"""
from src.config import DB_PATH
from src.agents.harness import ExecutionHarness


def init_database(db_path=DB_PATH):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    ExecutionHarness(db_path)


if __name__ == "__main__":
    init_database()
