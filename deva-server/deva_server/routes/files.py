"""文件路由: /ls /cat /download /rm。"""
from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response, StreamingResponse

from ..responses import ok


def build(files, auth) -> APIRouter:
    r = APIRouter()

    @r.get("/ls")
    def ls(workspace: str = Query(...), path: str = Query("."), _ = Depends(auth)):
        return ok(files.ls(workspace, path))

    @r.get("/cat")
    def cat(workspace: str = Query(...), path: str = Query(...), _ = Depends(auth)):
        return ok(files.cat(workspace, path))

    @r.get("/download")
    def download(workspace: str = Query(...), path: str = Query(...), _ = Depends(auth)):
        if files.is_file(workspace, path):
            p, content = files.open_file(workspace, path)
            return Response(
                content=content,
                media_type="application/octet-stream",
                headers={"Content-Disposition": f'attachment; filename="{p.name}"'},
            )
        tar_path, name = files.make_tar(workspace, path)
        return StreamingResponse(
            files.iter_tar(tar_path),
            media_type="application/x-tar",
            headers={"Content-Disposition": f'attachment; filename="{name}.tar"'},
        )

    @r.delete("/rm")
    def rm(workspace: str = Query(...), path: str = Query(...), _ = Depends(auth)):
        files.rm(workspace, path)
        return ok({"path": path})

    return r
