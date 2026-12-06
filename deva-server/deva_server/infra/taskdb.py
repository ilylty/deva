"""任务状态 SQLite: 表结构 + 读写辅助。

不持有长连接; 每次操作开新连接, 靠 SQLite 自身保证跨线程安全。
"""
import sqlite3
import time
from pathlib import Path

from .logging_setup import get_logger

log = get_logger()

SCHEMA = """CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    script TEXT,
    args TEXT,
    status TEXT,
    pid INTEGER,
    env TEXT,
    gpu TEXT,
    cwd TEXT,
    workspace TEXT,
    started REAL,
    finished REAL,
    returncode INTEGER
)"""

COLUMNS = ("id", "script", "args", "status", "pid", "env", "gpu",
           "cwd", "workspace", "started", "finished", "returncode")


class TaskDB:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        return c

    def init(self):
        with self.conn() as c:
            c.execute(SCHEMA)
            # 崩溃恢复: 重启后进程句柄已丢失, running 一律标记 interrupted
            cur = c.execute("UPDATE tasks SET status='interrupted' WHERE status='running'")
            if cur.rowcount:
                log.warning("崩溃恢复: %d 个 running 任务标记为 interrupted", cur.rowcount)

    # ---------- 写 ----------
    def insert(self, row: dict):
        values = tuple(row.get(k) for k in COLUMNS)
        with self.conn() as c:
            c.execute("INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", values)

    def set_running(self, task_id: str):
        with self.conn() as c:
            c.execute("UPDATE tasks SET status='running' WHERE id=? AND status<>'killed'",
                      (task_id,))

    def finish(self, task_id: str, status: str, returncode: int | None):
        """记录结束: returncode 总写; status 仅当仍 running 时覆盖。"""
        with self.conn() as c:
            c.execute("UPDATE tasks SET finished=?, returncode=? WHERE id=?",
                      (time.time(), returncode, task_id))
            c.execute("UPDATE tasks SET status=? WHERE id=? AND status='running'",
                      (status, task_id))

    def mark_killed(self, task_id: str):
        with self.conn() as c:
            c.execute(
                "UPDATE tasks SET status='killed', finished=? WHERE id=? AND status='running'",
                (time.time(), task_id),
            )

    # ---------- 读 ----------
    def all(self, include_finished: bool = True) -> list[dict]:
        with self.conn() as c:
            if include_finished:
                rows = c.execute("SELECT * FROM tasks ORDER BY started DESC").fetchall()
            else:
                rows = c.execute(
                    "SELECT * FROM tasks WHERE status='running' ORDER BY started DESC"
                ).fetchall()
        return [dict(r) for r in rows]

    def get(self, task_id: str) -> dict | None:
        with self.conn() as c:
            r = c.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        return dict(r) if r else None

    def status(self, task_id: str) -> str | None:
        with self.conn() as c:
            r = c.execute("SELECT status FROM tasks WHERE id=?", (task_id,)).fetchone()
        return r["status"] if r else None
