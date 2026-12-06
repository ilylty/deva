"""分片上传: 大文件切成块, 并行传输, 断点续传。

协议 (三端约定, 与客户端 chunked.py 对应):

    POST /sync/part        上传一块, 幂等 (同 chunk 重传覆盖)
    GET  /sync/parts       查已收到哪些块 → 断点续传只需传缺的
    POST /sync/finish      按序拼块 → 落成正式文件 → 清临时块
    DELETE /sync/parts     放弃一次上传, 清临时块

存储: work_root 同级 ``.upload_tmp/<upload_id>/`` 下分块, 全部收齐后
按序流式拼接写到目标, 再删临时目录。拼接用流式 copy, 不整文件进内存。
"""
import hashlib
import json
import os
import shutil
import threading
import uuid
from pathlib import Path

from ..infra.logging_setup import get_logger
from ..infra.paths import resolve_in_workspace, safe_rel_path, workspace_root

log = get_logger()

PART_SUFFIX = ".part"


class ChunkError(Exception):
    pass


class ChunkStore:
    """分片临时区。每个 upload_id 一个目录。"""

    def __init__(self, work_root: Path, tmp_root: Path | None = None):
        self.work_root = work_root
        self.tmp_root = tmp_root or (work_root.parent / ".upload_tmp")
        self.tmp_root.mkdir(parents=True, exist_ok=True)
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    # ---------- 路径 ----------
    def _lock(self, upload_id: str) -> threading.Lock:
        with self._guard:
            lk = self._locks.get(upload_id)
            if lk is None:
                lk = self._locks[upload_id] = threading.Lock()
            return lk

    def upload_dir(self, upload_id: str) -> Path:
        if not upload_id or "/" in upload_id or "\\" in upload_id or ".." in upload_id:
            raise ChunkError("非法 upload_id")
        return self.tmp_root / upload_id

    def part_path(self, upload_id: str, index: int) -> Path:
        return self.upload_dir(upload_id) / f"{index:06d}{PART_SUFFIX}"

    def meta_path(self, upload_id: str) -> Path:
        return self.upload_dir(upload_id) / "meta.json"

    # ---------- 元信息 ----------
    def begin(self, workspace: str, path: str, size: int, chunk_size: int,
              total_chunks: int, mtime: float) -> dict:
        """登记一次分片上传 (幂等: 同参数复用已有 upload_id)。"""
        workspace_root(self.work_root, workspace)   # 校验 workspace
        safe_rel_path(path)                          # 校验路径
        if total_chunks <= 0:
            raise ChunkError("total_chunks 必须 > 0")

        # 用内容指纹做 upload_id: 同一文件重跑 sync 能直接续传
        key = f"{workspace}|{path}|{size}|{chunk_size}|{int(mtime)}"
        upload_id = hashlib.sha256(key.encode()).hexdigest()[:24]
        d = self.upload_dir(upload_id)
        d.mkdir(parents=True, exist_ok=True)
        meta = {
            "upload_id": upload_id, "workspace": workspace, "path": path,
            "size": size, "chunk_size": chunk_size, "total_chunks": total_chunks,
            "mtime": mtime,
        }
        self.meta_path(upload_id).write_text(json.dumps(meta))
        return meta

    def read_meta(self, upload_id: str) -> dict:
        f = self.meta_path(upload_id)
        if not f.is_file():
            raise ChunkError("upload_id 不存在或已清理")
        return json.loads(f.read_text())

    # ---------- 分块 ----------
    def write_part(self, upload_id: str, index: int, src) -> int:
        """写入一块 (幂等: 重传覆盖)。src 为 UploadFile.file 之类的二进制流。"""
        meta = self.read_meta(upload_id)
        if index < 0 or index >= meta["total_chunks"]:
            raise ChunkError("chunk index 越界")
        dest = self.part_path(upload_id, index)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".tmp")
        total = 0
        with open(tmp, "wb") as out:
            while True:
                chunk = src.read(1 << 20)
                if not chunk:
                    break
                out.write(chunk)
                total += len(chunk)
        os.replace(tmp, dest)         # 原子可见, 避免拼合时读到半块
        return total

    def received(self, upload_id: str) -> list[int]:
        d = self.upload_dir(upload_id)
        if not d.is_dir():
            return []
        return sorted(int(f.name[:-len(PART_SUFFIX)])
                      for f in d.glob(f"*{PART_SUFFIX}")
                      if f.name[:-len(PART_SUFFIX)].isdigit())

    def status(self, upload_id: str) -> dict:
        meta = self.read_meta(upload_id)
        got = self.received(upload_id)
        missing = [i for i in range(meta["total_chunks"]) if i not in set(got)]
        return {"upload_id": upload_id, "total_chunks": meta["total_chunks"],
                "received": got, "missing": missing,
                "uploaded_bytes": sum(self.part_path(upload_id, i).stat().st_size
                                      for i in got)}

    # ---------- 合并 ----------
    def finish(self, upload_id: str) -> dict:
        """按序拼块 → 写目标文件 → 清临时块 → 更新 manifest。"""
        meta = self.read_meta(upload_id)
        missing = self.status(upload_id)["missing"]
        if missing:
            raise ChunkError(f"仍有 {len(missing)} 块未上传: {missing[:5]}...")

        dest = resolve_in_workspace(self.work_root, meta["workspace"], meta["path"])
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + f".{upload_id}.assembling")
        written = 0
        with open(tmp, "wb") as out:
            for i in range(meta["total_chunks"]):
                with open(self.part_path(upload_id, i), "rb") as fh:
                    while True:
                        buf = fh.read(1 << 20)
                        if not buf:
                            break
                        out.write(buf)
                        written += len(buf)
        if written != meta["size"]:
            os.unlink(tmp)
            raise ChunkError(f"拼接大小不符: {written} != {meta['size']}")
        os.replace(tmp, dest)
        self.discard(upload_id)
        log.info("chunked upload done ws=%s path=%s size=%d chunks=%d",
                 meta["workspace"], meta["path"], written, meta["total_chunks"])
        return {"path": meta["path"], "size": written,
                "mtime": meta["mtime"], "workspace": meta["workspace"]}

    def discard(self, upload_id: str):
        d = self.upload_dir(upload_id)
        if d.is_dir():
            shutil.rmtree(d, ignore_errors=True)
        with self._guard:
            self._locks.pop(upload_id, None)
