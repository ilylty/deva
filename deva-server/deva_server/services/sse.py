"""SSE 编码: 把子进程输出打成 ``data: {...}\\n\\n``。

单独成模块, 因为 tasks/envs 两处都要用, 且需要一致的解码约定
(客户端 console.read_sse 按同样格式解析)。
"""
import json


def sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def stdout_event(chunk: bytes) -> str:
    return sse({"type": "stdout", "data": chunk.decode(errors="replace")})


def log_event(line: str) -> str:
    return sse({"type": "log", "data": line})


def end_event(status: str, returncode: int | None = None) -> str:
    return sse({"type": "end", "status": status, "returncode": returncode})


def iter_proc_output(proc, chunk_size: int = 4096):
    """迭代子进程 stdout 分块 (阻塞读)。"""
    for chunk in iter(lambda: proc.stdout.read(chunk_size), b""):
        yield chunk
