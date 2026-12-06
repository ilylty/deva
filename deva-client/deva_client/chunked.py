"""分片上传: 大文件切块 → 并行传输 → 断点续传 → 失败重试。

为什么需要它: 单次 multipart 上传一个 GB 级文件时, 连接一断就全废, 且
Cloudflare/反代对单请求体积与时长都有限制。切成块后:

- 并行: 多块同时传, 吃满带宽;
- 可续: 每块独立落盘, 断了只补缺块 (upload_id 由内容指纹决定);
- 可重试: 单块失败退避重传, 不影响其它块。

服务端协议见 deva-server/deva_server/services/chunks.py。
"""
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .console import LinePrinter
from .errors import DevaError


@dataclass
class ChunkPlan:
    """一次分片上传的静态计划。"""

    upload_id: str
    total_chunks: int
    chunk_size: int
    size: int
    missing: list = field(default_factory=list)


@dataclass
class ChunkResult:
    uploaded: int = 0             # 本次实际传输的块数
    reused: int = 0               # 续传时已存在、跳过的块数
    retries: int = 0              # 累计重试次数
    elapsed: float = 0.0
    errors: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _unwrap(resp: dict):
    if not isinstance(resp, dict) or not resp.get("ok"):
        detail = (resp or {}).get("error") or (resp or {}).get("detail") or "unknown error"
        raise DevaError(f"HTTP {detail}")
    return resp.get("data")


def read_chunk(fh, offset: int, length: int) -> bytes:
    """按偏移读一块。单线程读同一文件句柄不安全, 调用方传独立句柄。"""
    fh.seek(offset)
    return fh.read(length)


def plan(transport, workspace: str, path: str, size: int, mtime: float,
         chunk_size: int) -> ChunkPlan:
    """向服务端登记分片任务, 拿回 upload_id 与缺失块 (断点续传)。"""
    total = max(1, -(-size // chunk_size))
    data = _unwrap(transport.sync_begin(workspace, path, size, mtime,
                                        chunk_size, total))
    return ChunkPlan(
        upload_id=data["upload_id"],
        total_chunks=data.get("total_chunks", total),
        chunk_size=chunk_size,
        size=size,
        missing=list(data.get("missing") or []),
    )


def _send_one(src: Path, transport, up_id: str, index: int, chunk_size: int,
              offset: int, length: int):
    with open(src, "rb") as fh:
        payload = read_chunk(fh, offset, length)
    if len(payload) != length:
        raise DevaError(f"本地读取块 {index} 长度不符: {len(payload)} != {length}")
    return _unwrap(transport.sync_upload_part(up_id, index, payload))


def upload_chunked(
    src: Path,
    transport_factory: Callable,
    workspace: str,
    path: str,
    mtime: float,
    chunk_size: int,
    jobs: int,
    retries: int = 3,
    backoff: float = 1.5,
    printer: LinePrinter | None = None,
    label: str | None = None,
) -> ChunkResult:
    """完整的分片上传流程: begin → 并行传缺块(带重试) → finish。"""
    printer = printer or LinePrinter()
    label = label or path
    size = src.stat().st_size
    result = ChunkResult()
    t0 = time.time()

    # 1) 登记 (含续传状态)
    try:
        p = plan(transport_factory(), workspace, path, size, mtime, chunk_size)
    except DevaError as e:
        result.errors.append(("begin", path, str(e)))
        result.elapsed = time.time() - t0
        return result

    result.reused = p.total_chunks - len(p.missing)
    if result.reused:
        printer.out(f"  ~ {label} 续传: 已有 {result.reused}/{p.total_chunks} 块")

    # 2) 并行传缺块, 单块失败按指数退避重试
    def send(index: int) -> int:
        offset = index * chunk_size
        length = min(chunk_size, size - offset)
        last = None
        for attempt in range(retries + 1):
            try:
                _send_one(src, transport_factory(), p.upload_id, index,
                          chunk_size, offset, length)
                return attempt          # 返回该块消耗的重试次数
            except (DevaError, OSError) as e:
                last = e
                if attempt < retries:
                    time.sleep(backoff ** attempt)
                    continue
        raise DevaError(f"块 {index} 重试 {retries} 次仍失败: {last}")

    if p.missing:
        with ThreadPoolExecutor(max_workers=max(1, jobs), thread_name_prefix="chunk") as pool:
            futures = {pool.submit(send, i): i for i in p.missing}
            try:
                for fut in as_completed(futures):
                    index = futures[fut]
                    try:
                        used = fut.result()
                        result.uploaded += 1
                        result.retries += used
                    except (DevaError, OSError) as e:
                        result.errors.append(("part", f"{label}#{index}", str(e)))
            except KeyboardInterrupt:
                pool.shutdown(wait=False, cancel_futures=True)
                printer.err(f"\n  ! {label} 分片上传被中断 (已传块保留, 可重跑续传)")
                result.elapsed = time.time() - t0
                return result

    if result.errors:
        result.elapsed = time.time() - t0
        return result

    # 3) 拼合落盘
    try:
        _unwrap(transport_factory().sync_finish(p.upload_id, workspace))
    except DevaError as e:
        result.errors.append(("finish", path, str(e)))
    result.elapsed = time.time() - t0
    return result
