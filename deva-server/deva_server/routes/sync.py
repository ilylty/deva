"""同步路由: 整文件直传 + 分片上传。

三条路径:
    /sync/file      小文件一次性上传 (向后兼容)
    /sync/part      大文件分片上传 (并行/续传的基础)
    /sync/finish    拼块落盘

async 端点里, 落盘/拼合/manifest 写全部甩进线程池, 事件循环只负责收包,
这样 N 个并发上传不会互相阻塞, 也不会把大文件读进内存。
"""
from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel

from ..responses import ok


class SyncManifestReq(BaseModel):
    workspace: str
    files: dict  # {path: {"mtime": float, "size": int}}


class BeginReq(BaseModel):
    workspace: str
    path: str
    size: int
    mtime: float
    chunk_size: int = 4 * 1024 * 1024
    total_chunks: int | None = None


class FinishReq(BaseModel):
    upload_id: str
    workspace: str


def build(sync, chunks, auth) -> APIRouter:
    r = APIRouter()

    # ---------- 差集 ----------
    @r.post("/sync/manifest")
    def sync_manifest(req: SyncManifestReq, _ = Depends(auth)):
        return ok(sync.diff(req.workspace, req.files))

    # ---------- 整文件 ----------
    @r.post("/sync/file")
    async def sync_file(
        workspace: str = Form(...),
        path: str = Form(...),
        mtime: float = Form(...),
        size: int = Form(...),
        file: UploadFile = File(...),
        _ = Depends(auth),
    ):
        dest = sync.target(workspace, path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        await run_in_threadpool(sync.dump_upload, file.file, dest)
        await run_in_threadpool(sync.commit_upload, workspace, path, mtime, size)
        return ok({"path": path, "size": size})

    @r.delete("/sync/file")
    def sync_delete(workspace: str = Query(...), path: str = Query(...), _ = Depends(auth)):
        sync.delete(workspace, path)
        return ok({"path": path})

    # ---------- 分片 ----------
    @r.post("/sync/begin")
    def sync_begin(req: BeginReq, _ = Depends(auth)):
        """登记分片上传, 返回 upload_id 与已收块 (断点续传)。"""
        total = req.total_chunks or -(-req.size // max(1, req.chunk_size))
        meta = chunks.begin(req.workspace, req.path, req.size,
                            req.chunk_size, total, req.mtime)
        st = chunks.status(meta["upload_id"])
        return ok({**meta, "received": st["received"], "missing": st["missing"]})

    @r.post("/sync/part")
    async def sync_part(
        upload_id: str = Form(...),
        index: int = Form(...),
        file: UploadFile = File(...),
        _ = Depends(auth),
    ):
        """上传一块。幂等: 同 index 重传覆盖 (重试安全)。"""
        n = await run_in_threadpool(chunks.write_part, upload_id, index, file.file)
        return ok({"upload_id": upload_id, "index": index, "size": n})

    @r.get("/sync/parts")
    def sync_parts(upload_id: str = Query(...), _ = Depends(auth)):
        """查已收/缺失块, 供客户端续传。"""
        return ok(chunks.status(upload_id))

    @r.post("/sync/finish")
    async def sync_finish(req: FinishReq, _ = Depends(auth)):
        """拼块 → 落正式文件 → 更新 manifest。"""
        info = await run_in_threadpool(chunks.finish, req.upload_id)
        await run_in_threadpool(sync.commit_upload, info["workspace"], info["path"],
                                info["mtime"], info["size"])
        return ok(info)

    @r.delete("/sync/parts")
    def sync_parts_delete(upload_id: str = Query(...), _ = Depends(auth)):
        chunks.discard(upload_id)
        return ok({"upload_id": upload_id, "discarded": True})

    return r
