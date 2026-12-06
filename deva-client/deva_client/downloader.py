"""分块并行下载: 大文件切成段 → 多线程取区间 → 按偏移写入 → 失败重试。

与上传的对称设计。单连接在长肥管道/隧道下经常被中途掐断 (实测 10054),
分成多段并行既能提升吞吐, 也让单段失败只影响那一段。

服务端接口:
    GET /download/stat          {type, size, mtime}
    GET /download/range?start=&length=   返回该区间字节

写入策略: 先按 size 预分配本地文件, 每段用独立文件句柄 ``seek(offset)``
后写入, 不持有整块在内存, 也不需要最后拼接一次。
"""
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .console import LinePrinter
from .errors import DevaError

DEFAULT_CHUNK_SIZE = 4 * 1024 * 1024      # 4 MiB
DEFAULT_RETRIES = 3
DEFAULT_JOBS = 8


@dataclass
class DownloadResult:
    size: int = 0
    chunks: int = 0
    retries: int = 0
    elapsed: float = 0.0
    errors: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _unwrap(resp: dict):
    if not isinstance(resp, dict) or not resp.get("ok"):
        detail = (resp or {}).get("error") or (resp or {}).get("detail") or "unknown error"
        raise DevaError(str(detail))
    return resp.get("data")


def write_at(fh, offset: int, data: bytes):
    """把一段字节写到文件指定偏移。"""
    fh.seek(offset)
    fh.write(data)


def download_chunked(
    transport_factory: Callable,
    workspace: str,
    remote_path: str,
    local_path: Path,
    jobs: int = DEFAULT_JOBS,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    retries: int = DEFAULT_RETRIES,
    backoff: float = 1.5,
    printer: LinePrinter | None = None,
) -> DownloadResult:
    """分块并行下载单个文件。"""
    printer = printer or LinePrinter()
    result = DownloadResult()
    t0 = time.time()

    try:
        st = _unwrap(transport_factory().download_stat(workspace, remote_path))
    except DevaError as e:
        result.errors.append(("stat", remote_path, str(e)))
        result.elapsed = time.time() - t0
        return result

    size = int(st.get("size") or 0)
    result.size = size
    if size == 0:
        local_path.parent.mkdir(parents=True, exist_ok=True)
        local_path.write_bytes(b"")
        result.elapsed = time.time() - t0
        return result

    segments = [(off, min(chunk_size, size - off)) for off in range(0, size, chunk_size)]
    result.chunks = len(segments)

    local_path.parent.mkdir(parents=True, exist_ok=True)
    # 预分配, 让各段 seek+write 直接落在最终位置, 免去最后拼接
    with open(local_path, "wb") as f:
        f.truncate(size)

    def fetch(offset: int, length: int) -> int:
        last = None
        for attempt in range(retries + 1):
            try:
                data = transport_factory().download_range(
                    workspace, remote_path, offset, length)
                if len(data) != length:
                    raise DevaError(f"段长度不符: {len(data)} != {length}")
                with open(local_path, "r+b") as f:
                    write_at(f, offset, data)
                return attempt
            except (DevaError, OSError) as e:
                last = e
                if attempt < retries:
                    time.sleep(backoff ** attempt)
                    continue
        raise DevaError(f"段 {offset} 重试 {retries} 次仍失败: {last}")

    if len(segments) == 1:
        # 单段不必开线程池
        try:
            result.retries += fetch(*segments[0])
        except DevaError as e:
            result.errors.append(("chunk", remote_path, str(e)))
        result.elapsed = time.time() - t0
        return result

    with ThreadPoolExecutor(max_workers=max(1, jobs), thread_name_prefix="dl") as pool:
        futures = {pool.submit(fetch, off, ln): (off, ln) for off, ln in segments}
        try:
            for fut in as_completed(futures):
                off, ln = futures[fut]
                try:
                    result.retries += fut.result()
                except (DevaError, OSError) as e:
                    result.errors.append(("chunk", f"{remote_path}@{off}", str(e)))
        except KeyboardInterrupt:
            pool.shutdown(wait=False, cancel_futures=True)
            printer.err(f"\n  ! {remote_path} 下载被中断 (本地文件不完整)")
            result.elapsed = time.time() - t0
            return result

    if result.errors:
        result.elapsed = time.time() - t0
        return result

    actual = local_path.stat().st_size
    if actual != size:
        result.errors.append(("size", remote_path, f"落盘 {actual} != 远端 {size}"))
    result.elapsed = time.time() - t0
    return result
