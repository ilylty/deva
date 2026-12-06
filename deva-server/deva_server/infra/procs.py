"""运行中进程注册表: task_id → Popen。

服务端重启后句柄丢失, 由 TaskDB.init() 的崩溃恢复兜底。
"""
import subprocess
import threading


class ProcRegistry:
    def __init__(self):
        self._procs: dict[str, subprocess.Popen] = {}
        self._lock = threading.Lock()

    def add(self, task_id: str, proc: subprocess.Popen):
        with self._lock:
            self._procs[task_id] = proc

    def get(self, task_id: str) -> subprocess.Popen | None:
        with self._lock:
            return self._procs.get(task_id)

    def pop(self, task_id: str) -> subprocess.Popen | None:
        with self._lock:
            return self._procs.pop(task_id, None)

    def alive(self, task_id: str) -> bool:
        p = self.get(task_id)
        return bool(p and p.poll() is None)

    def count(self) -> int:
        with self._lock:
            return len(self._procs)


# 单进程内共享一份
PROCS = ProcRegistry()
