"""路径安全: workspace 名与相对路径的越界校验。

所有对外路径都必须过这里, 避免 ../ 或绝对路径逃出 workspace。
"""
import os
from pathlib import Path

from fastapi import HTTPException


def check_workspace_name(workspace: str) -> Path:
    """校验 workspace 名 (相对、无 ..), 返回相对 Path。"""
    ws = Path(workspace)
    if not workspace or ws.is_absolute() or ".." in ws.parts:
        raise HTTPException(status_code=400, detail="bad workspace name")
    return ws


def safe_rel_path(path: str) -> Path:
    """校验相对路径安全 (非绝对 / 无 ..), 返回 Path。"""
    p = Path(path)
    if p.is_absolute() or ".." in p.parts:
        raise HTTPException(status_code=400, detail=f"bad path: {path}")
    return p


def workspace_root(work_root: Path, workspace: str) -> Path:
    """返回 workspace 根目录 (不存在则创建)。"""
    ws = check_workspace_name(workspace)
    root = Path(work_root) / ws
    root.mkdir(parents=True, exist_ok=True)
    return root


def resolve_in_workspace(work_root: Path, workspace: str, path: str) -> Path:
    """把 workspace 下的相对路径解析成绝对路径, 并确保未逃逸。

    注意 Windows: 当目标文件的父目录尚未存在时, Path.resolve() 会返回带长路径
    前缀 (\\\\?\\) 的路径, 而已存在的 root 解析结果不带前缀, 于是 relative_to
    会误判为逃逸。所以这里不用 resolve() 拼子路径, 而是先拿已存在的 root 的
    解析结果, 再拼相对路径做纯字符串层面的规整。
    """
    root = workspace_root(work_root, workspace).resolve()
    rel = safe_rel_path(path)
    # normpath 处理 a/../b 这类内部回退, 不触盘, 避免上面的 Windows 前缀问题
    joined = os.path.normpath(os.path.join(str(root), str(rel)))
    cand = Path(joined)
    # 统一大小写比较 (Windows 不区分); POSIX 上该分支等价于直接比较
    if not is_within(cand, root):
        raise HTTPException(status_code=400, detail="path escapes workspace")
    return cand


def is_within(child: Path, parent: Path) -> bool:
    """判断 child 是否在 parent 之内 (纯路径比较, 不碰磁盘)。"""
    c = os.path.normcase(os.path.normpath(str(child)))
    p = os.path.normcase(os.path.normpath(str(parent)))
    if c == p:
        return True
    return c.startswith(p + os.sep)
