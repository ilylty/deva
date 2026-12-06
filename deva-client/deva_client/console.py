"""终端输出: 线程安全行输出 + SSE 解码。

单独成模块, 让 commands / 并行同步都能用, 且不反向依赖 cli。
"""
import json
import sys
import threading


class LinePrinter:
    """行级线程安全输出。并行上传时避免多线程 print 交错成半行。"""

    def __init__(self):
        self._lock = threading.Lock()

    def out(self, line: str = ""):
        self._write(line, sys.stdout)

    def err(self, line: str = ""):
        self._write(line, sys.stderr)

    def _write(self, line: str, stream):
        with self._lock:
            stream.write(line + "\n")
            stream.flush()

    # 别名, 方便调用点表达意图
    def info(self, line: str = ""):
        self.out(line)

    def warn(self, line: str = ""):
        self.err(line)


def write_raw(data: str, stream=None):
    """不经锁的裸写 (单线程场景: 流式 stdout 转发)。"""
    stream = stream or sys.stdout
    stream.write(data)
    stream.flush()


def read_sse(resp):
    """读 SSE 流, yield 事件 dict。resp 是 urlopen 返回的可迭代 response。"""
    for raw in resp:
        if not raw:
            continue
        line = raw.decode(errors="replace")
        if line.startswith("data: "):
            payload = line[6:].strip()
            try:
                yield json.loads(payload)
            except Exception:
                pass


def stream_to_stdout(resp, on_end=None) -> tuple:
    """把 SSE 的 stdout 事件转发到 stdout, 返回 (returncode, status)。"""
    rc = None
    status = None
    for ev in read_sse(resp):
        t = ev.get("type")
        if t == "stdout":
            write_raw(ev.get("data", ""))
        elif t == "end":
            rc = ev.get("returncode")
            status = ev.get("status")
            if on_end:
                on_end(ev)
    return rc, status
