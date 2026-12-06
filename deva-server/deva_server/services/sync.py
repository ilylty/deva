"""同步服务: manifest 差集 + 落盘 + 删除。

并发安全要点 (并行上传的前提):
- manifest 是「读-改-写」, 必须按 workspace 串行化;
- 写盘用原子 replace, 避免并发读读到半截 JSON;
- 上传落盘走流式, 不把整文件读进内存。
"""
import json
import os
import threading
import uuid
from pathlib import Path

from ..infra.logging_setup import get_logger
from ..infra.paths import resolve_in_workspace, safe_rel_path, workspace_root

log = get_logger()


class SyncError(Exception):
    pass


class SyncService:
    def __init__(self, work_root: Path, manifests_dir: Path):
        self.work_root = work_root
        self.manifests_dir = manifests_dir
        self.manifests_dir.mkdir(parents=True, exist_ok=True)
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()

    # ---------- lock ----------
    def lock(self, workspace: str) -> threading.Lock:
        with self._locks_guard:
            lk = self._locks.get(workspace)
            if lk is None:
                lk = self._locks[workspace] = threading.Lock()
            return lk

    # ---------- manifest ----------
    def manifest_path(self, workspace: str) -> Path:
        return self.manifests_dir / f"{workspace}.json"

    def load_manifest(self, workspace: str) -> dict:
        f = self.manifest_path(workspace)
        if f.exists():
            try:
                return json.loads(f.read_text())
            except Exception:
                log.warning("manifest 损坏, 重置: %s", f)
        return {}

    def save_manifest(self, workspace: str, m: dict):
        self.manifests_dir.mkdir(parents=True, exist_ok=True)
        f = self.manifest_path(workspace)
        tmp = f.with_name(f"{f.name}.{uuid.uuid4().hex}.tmp")
        tmp.write_text(json.dumps(m, indent=2))
        os.replace(tmp, f)

    def update_entry(self, workspace: str, path: str, info: dict | None = None):
        """锁内读-改-写。info=None 表示删记录。"""
        with self.lock(workspace):
            m = self.load_manifest(workspace)
            if info is None:
                m.pop(path, None)
            else:
                m[path] = info
            self.save_manifest(workspace, m)

    # ---------- 差集 ----------
    def diff(self, workspace: str, files: dict) -> dict:
        workspace_root(self.work_root, workspace)     # 校验 + 建目录
        with self.lock(workspace):
            manifest = self.load_manifest(workspace)
        files = files or {}
        to_upload = []
        for p, info in files.items():
            try:
                safe_rel_path(p)
            except Exception:
                log.warning("sync manifest 跳过非法路径: %s", p)
                continue
            cur = manifest.get(p)
            if (cur is None
                    or cur.get("mtime") != info.get("mtime")
                    or cur.get("size") != info.get("size")):
                to_upload.append(p)
        to_delete = [p for p in manifest if p not in files]
        log.info("sync manifest ws=%s local=%d remote=%d to_upload=%d to_delete=%d",
                 workspace, len(files), len(manifest), len(to_upload), len(to_delete))
        return {"to_upload": to_upload, "to_delete": to_delete}

    # ---------- 落盘 ----------
    def target(self, workspace: str, path: str) -> Path:
        return resolve_in_workspace(self.work_root, workspace, path)

    @staticmethod
    def dump_upload(src, dest: Path) -> int:
        """把 UploadFile 底层文件对象流式写入 dest (在线程池里跑)。"""
        src.seek(0)
        total = 0
        with open(dest, "wb") as out:
            while True:
                chunk = src.read(1 << 20)
                if not chunk:
                    break
                out.write(chunk)
                total += len(chunk)
        return total

    def commit_upload(self, workspace: str, path: str, mtime: float, size: int):
        self.update_entry(workspace, path, {"mtime": mtime, "size": size})
        log.debug("sync upload ws=%s path=%s size=%d", workspace, path, size)

    def delete(self, workspace: str, path: str):
        dest = self.target(workspace, path)
        if dest.is_file():
            dest.unlink()
        self.update_entry(workspace, path, None)
        log.debug("sync delete ws=%s path=%s", workspace, path)
