"""远端文件服务: ls / cat / download(文件或 tar 目录) / rm。"""
import os
import shutil
import tarfile
import tempfile
from pathlib import Path

from ..infra.logging_setup import get_logger
from ..infra.paths import resolve_in_workspace, workspace_root

log = get_logger()


class FileError(Exception):
    pass


class FileService:
    def __init__(self, work_root: Path):
        self.work_root = work_root

    def resolve(self, workspace: str, path: str) -> Path:
        return resolve_in_workspace(self.work_root, workspace, path)

    # ---------- ls ----------
    def ls(self, workspace: str, path: str = ".") -> dict:
        p = self.resolve(workspace, path)
        if not p.exists():
            raise FileError("no such path")
        if p.is_file():
            st = p.stat()
            items = [{"name": p.name, "type": "file",
                      "size": st.st_size, "mtime": st.st_mtime}]
        else:
            items = []
            for c in sorted(p.iterdir()):
                st = c.stat()
                items.append({
                    "name": c.name,
                    "type": "dir" if c.is_dir() else "file",
                    "size": st.st_size if c.is_file() else 0,
                    "mtime": st.st_mtime,
                })
        log.debug("ls ws=%s path=%s -> %d items", workspace, path, len(items))
        return {"items": items, "path": path}

    # ---------- cat ----------
    def cat(self, workspace: str, path: str) -> dict:
        p = self.resolve(workspace, path)
        if not p.is_file():
            raise FileError("no such file")
        log.debug("cat ws=%s path=%s size=%d", workspace, path, p.stat().st_size)
        return {"content": p.read_text(errors="replace"), "path": path}

    # ---------- download ----------
    def stat(self, workspace: str, path: str) -> dict:
        """供客户端决定直拉还是分片并行。"""
        p = self.resolve(workspace, path)
        if not p.exists():
            raise FileError("no such path")
        if p.is_dir():
            return {"path": path, "type": "dir", "size": 0}
        st = p.stat()
        return {"path": path, "type": "file", "size": st.st_size,
                "mtime": st.st_mtime}

    def read_range(self, workspace: str, path: str, start: int, length: int) -> bytes:
        """读取 [start, start+length) 区间。分块下载的基本单元。"""
        if start < 0 or length <= 0:
            raise FileError(f"非法区间: start={start} length={length}")
        p = self.resolve(workspace, path)
        if not p.is_file():
            raise FileError("no such file")
        size = p.stat().st_size
        if start >= size:
            raise FileError(f"start {start} 超出文件大小 {size}")
        length = min(length, size - start)
        with open(p, "rb") as f:
            f.seek(start)
            return f.read(length)

    def is_file(self, workspace: str, path: str) -> bool:
        return self.resolve(workspace, path).is_file()

    def open_file(self, workspace: str, path: str) -> tuple[Path, bytes]:
        p = self.resolve(workspace, path)
        if not p.exists():
            raise FileError("no such path")
        log.info("download file ws=%s path=%s size=%d", workspace, path, p.stat().st_size)
        return p, p.read_bytes()

    def make_tar(self, workspace: str, path: str) -> tuple[str, str]:
        """把目录打成临时 tar, 返回 (tar_path, 目录名)。用完需 unlink。"""
        p = self.resolve(workspace, path)
        if not p.exists():
            raise FileError("no such path")
        log.info("download dir ws=%s path=%s as tar", workspace, path)
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".tar")
        tmp.close()
        try:
            with tarfile.open(tmp.name, mode="w") as tar:
                for f in sorted(p.rglob("*")):
                    if f.is_file():
                        tar.add(str(f), arcname=f.relative_to(p).as_posix())
        except Exception as e:
            os.unlink(tmp.name)
            raise FileError(f"tar failed: {e}")
        return tmp.name, p.name

    def iter_tar(self, tar_path: str, chunk: int = 65536):
        """流式读 tar, 结束后删临时文件。"""
        try:
            with open(tar_path, "rb") as fh:
                while True:
                    b = fh.read(chunk)
                    if not b:
                        break
                    yield b
        finally:
            try:
                os.unlink(tar_path)
            except OSError:
                pass

    # ---------- rm ----------
    def rm(self, workspace: str, path: str):
        p = self.resolve(workspace, path)
        if not p.exists():
            raise FileError("no such path")
        root = workspace_root(self.work_root, workspace).resolve()
        if p == root:
            raise FileError("refuse to remove workspace root")
        if p.is_dir():
            shutil.rmtree(p)
        else:
            p.unlink()
        log.warning("rm ws=%s path=%s", workspace, path)
