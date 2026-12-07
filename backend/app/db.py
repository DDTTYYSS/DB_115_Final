"""PostgreSQL connection pool。

`with tx() as conn:` 區塊就是一個 transaction：正常離開 COMMIT，
有例外（包含 HTTPException）則 ROLLBACK。
"""
from contextlib import contextmanager

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import DATABASE_URL

pool = ConnectionPool(
    DATABASE_URL,
    min_size=2,
    max_size=10,
    kwargs={"row_factory": dict_row},
    # 取出連線前先確認它還活著；資料庫重啟後不會把斷掉的連線交給請求
    check=ConnectionPool.check_connection,
    open=False,
)


@contextmanager
def tx():
    with pool.connection() as conn:
        yield conn
