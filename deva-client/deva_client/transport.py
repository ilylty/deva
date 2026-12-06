"""传输层: 纯 HTTP, 不认识 workspace/任务语义, 只认 URL + token。

设计约束:
- 只依赖标准库 (urllib), 保持零第三方依赖。
- 无模块级可变状态, 可在线程池里并发创建实例 (deva sync 的并行上传依赖这点)。
- 所有非 2xx / 连接失败统一抛 DevaError, 不泄漏 urllib 细节。
"""
import json
import logging
import time
import urllib.error
import urllib.request
import uuid
from urllib.parse import urlencode

from .errors import DevaError

log = logging.getLogger("deva.cli")

# Cloudflare 免费套餐会拦截 Python-urllib 默认 UA (error 1010); 自定义 UA 绕过
CLIENT_UA = "deva-client/0.3.0"

# SSE 流 (exec/logs/env run) 没有总超时, 用这个值表示「不超时」
NO_TIMEOUT = None


class Transport:
    """单个设备 (一个 url + 一个 token) 的 HTTP 通道。"""

    def __init__(self, url: str, token: str, timeout: float = 30.0):
        self.url = url.rstrip("/")
        self.token = token
        self.timeout = timeout

    # ---------- 底层 ----------
    def _headers(self, extra: dict | None = None) -> dict:
        h = {"Authorization": f"Bearer {self.token}", "User-Agent": CLIENT_UA}
        if extra:
            h.update(extra)
        return h

    def _open(self, req: urllib.request.Request, timeout: float | None = None, label: str = ""):
        """urlopen 包装: 统一异常转换与耗时日志。"""
        t0 = time.time()
        try:
            return urllib.request.urlopen(req, timeout=self.timeout if timeout is None else timeout)
        except urllib.error.HTTPError as e:
            raw = e.read().decode(errors="replace")
            dur = (time.time() - t0) * 1000
            try:
                msg = json.loads(raw)
            except Exception:
                msg = raw
            log.warning("<< %s HTTP %d %.0fms %s %s", label, e.code, dur, msg, req.full_url)
            raise DevaError(f"HTTP {e.code}: {msg}") from None
        except urllib.error.URLError as e:
            dur = (time.time() - t0) * 1000
            log.error("<< %s conn failed %.0fms %s", label, dur, e.reason)
            raise DevaError(f"连接失败: {e.reason}") from None

    def _json(self, method: str, path: str, params: dict | None = None,
              body: dict | None = None, timeout: float | None = None):
        url = self.url + path
        if params:
            url += "?" + urlencode(params)
        data = None
        extra = {}
        if body is not None:
            data = json.dumps(body).encode()
            extra["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, method=method, headers=self._headers(extra))
        log.debug(">> %s %s body=%s", method, url, body)
        with self._open(req, timeout=timeout, label=f"{method} {path}") as r:
            raw = r.read().decode()
        return json.loads(raw) if raw else {}

    def _stream(self, req: urllib.request.Request, label: str):
        """返回未读取的 response 对象, 调用方自行迭代 (SSE)。"""
        return self._open(req, timeout=NO_TIMEOUT, label=label)

    # 兼容旧版私有方法名 (deva_client.api.Client._req)
    def _req(self, method, path, params=None, body=None):
        return self._json(method, path, params=params, body=body)

    # ---------- 通用 ----------
    def health(self):
        return self._json("GET", "/health")

    def gpu(self):
        return self._json("GET", "/gpu")

    # ---------- 任务 ----------
    def run(self, script, args=None, env=None, gpu=None, cwd=".", workspace="default"):
        return self._json("POST", "/run", body={
            "script": script, "args": args or [], "env": env,
            "gpu": gpu, "cwd": cwd, "workspace": workspace,
        })

    def tasks(self, all=False):
        return self._json("GET", "/tasks", params={"all": "1"} if all else None)

    def task(self, task_id):
        return self._json("GET", f"/tasks/{task_id}")

    def logs(self, task_id, tail=0):
        return self._json("GET", f"/tasks/{task_id}/logs",
                          params={"tail": str(tail)} if tail else None)

    def kill(self, task_id):
        return self._json("POST", f"/tasks/{task_id}/kill")

    # ---------- SSE 流 ----------
    def _sse_request(self, method: str, path: str, body: dict | None = None,
                     params: dict | None = None) -> urllib.request.Request:
        url = self.url + path
        if params:
            url += "?" + urlencode(params)
        data = json.dumps(body).encode() if body is not None else None
        extra = {"Content-Type": "application/json"} if data else {}
        return urllib.request.Request(url, data=data, method=method, headers=self._headers(extra))

    def exec_run(self, script, args=None, env=None, gpu=None, cwd=".", workspace="default"):
        req = self._sse_request("POST", "/exec", body={
            "script": script, "args": args or [], "env": env,
            "gpu": gpu, "cwd": cwd, "workspace": workspace,
        })
        return self._stream(req, "POST /exec")

    def logs_follow(self, task_id, tail=0):
        params = {"follow": "1"}
        if tail:
            params["tail"] = str(tail)
        req = self._sse_request("GET", f"/tasks/{task_id}/logs", params=params)
        return self._stream(req, f"GET /tasks/{task_id}/logs")

    # ---------- 环境 ----------
    def env_ls(self):
        return self._json("GET", "/env/ls")

    def env_create(self, name, python=None):
        return self._json("POST", "/env/create", body={"name": name, "python": python})

    def env_run(self, name, cmd, cwd=".", workspace="default"):
        req = self._sse_request("POST", "/env/run", body={
            "name": name, "cmd": cmd, "cwd": cwd, "workspace": workspace,
        })
        return self._stream(req, "POST /env/run")

    def env_pip(self, name, action, packages=None, extra=None):
        req = self._sse_request("POST", "/env/pip", body={
            "name": name, "action": action, "packages": packages or [], "extra": extra,
        })
        return self._stream(req, "POST /env/pip")

    # ---------- 同步 ----------
    def sync_manifest(self, workspace, files):
        return self._json("POST", "/sync/manifest",
                          body={"workspace": workspace, "files": files})

    def sync_delete(self, workspace, path):
        return self._json("DELETE", "/sync/file",
                          params={"workspace": workspace, "path": path})

    def sync_upload(self, workspace, path, mtime, size, filebytes, filename=None):
        """multipart 上传单文件 (小文件直传)。"""
        boundary = "----deva" + uuid.uuid4().hex
        fields = {"workspace": workspace, "path": path, "mtime": str(mtime), "size": str(size)}
        data = self._multipart(boundary, fields, filebytes,
                               filename or path.split("/")[-1])
        req = urllib.request.Request(
            self.url + "/sync/file", data=data, method="POST",
            headers=self._headers({"Content-Type": f"multipart/form-data; boundary={boundary}"}),
        )
        log.debug(">> POST %s path=%s size=%d", self.url + "/sync/file", path, size)
        with self._open(req, label="POST /sync/file") as r:
            raw = r.read().decode()
        return json.loads(raw) if raw else {}

    # ---------- 分片上传 ----------
    def sync_begin(self, workspace, path, size, mtime, chunk_size, total_chunks=None):
        """登记分片上传, 返回 upload_id + 已收/缺失块。"""
        return self._json("POST", "/sync/begin", body={
            "workspace": workspace, "path": path, "size": size,
            "mtime": mtime, "chunk_size": chunk_size,
            "total_chunks": total_chunks,
        })

    def sync_upload_part(self, upload_id, index, filebytes):
        """上传一块。幂等, 重传安全。"""
        boundary = "----deva" + uuid.uuid4().hex
        data = self._multipart(boundary, {"upload_id": upload_id, "index": str(index)},
                               filebytes, f"{index:06d}.part")
        req = urllib.request.Request(
            self.url + "/sync/part", data=data, method="POST",
            headers=self._headers({"Content-Type": f"multipart/form-data; boundary={boundary}"}),
        )
        log.debug(">> POST /sync/part upload=%s index=%d size=%d", upload_id, index, len(filebytes))
        with self._open(req, label="POST /sync/part") as r:
            raw = r.read().decode()
        return json.loads(raw) if raw else {}

    def sync_parts(self, upload_id):
        return self._json("GET", "/sync/parts", params={"upload_id": upload_id})

    def sync_finish(self, upload_id, workspace):
        return self._json("POST", "/sync/finish",
                          body={"upload_id": upload_id, "workspace": workspace})

    def sync_discard(self, upload_id):
        return self._json("DELETE", "/sync/parts", params={"upload_id": upload_id})

    @staticmethod
    def _multipart(boundary: str, fields: dict, payload: bytes, filename: str) -> bytes:
        parts = []
        for k, v in fields.items():
            parts.append(
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
            )
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
            f"Content-Type: application/octet-stream\r\n\r\n".encode()
        )
        parts.append(payload)
        parts.append(f"\r\n--{boundary}--\r\n".encode())
        return b"".join(parts)

    # ---------- 文件 ----------
    def ls(self, workspace, path="."):
        return self._json("GET", "/ls", params={"workspace": workspace, "path": path})

    def cat(self, workspace, path):
        return self._json("GET", "/cat", params={"workspace": workspace, "path": path})

    def rm(self, workspace, path):
        return self._json("DELETE", "/rm", params={"workspace": workspace, "path": path})

    def download_file(self, workspace, path, local_path):
        """流式下载到 local_path, 返回 (size, content_type)。单连接, 大文件请用 chunked.py。"""
        url = self.url + "/download?" + urlencode({"workspace": workspace, "path": path})
        req = urllib.request.Request(url, method="GET", headers=self._headers())
        log.debug(">> GET %s -> %s", url, local_path)
        with self._open(req, timeout=300, label="GET /download") as r:
            ctype = r.headers.get("Content-Type", "")
            total = 0
            with open(local_path, "wb") as f:
                while True:
                    chunk = r.read(65536)
                    if not chunk:
                        break
                    f.write(chunk)
                    total += len(chunk)
        return total, ctype

    # ---------- 分片下载 ----------
    def download_stat(self, workspace, path):
        """返回 {type, size, mtime}。"""
        return self._json("GET", "/download/stat",
                          params={"workspace": workspace, "path": path})

    def download_range(self, workspace, path, start, length) -> bytes:
        """取 [start, start+length)。失败抛 DevaError, 由调用方重试。"""
        url = self.url + "/download/range?" + urlencode({
            "workspace": workspace, "path": path,
            "start": start, "length": length,
        })
        req = urllib.request.Request(url, method="GET", headers=self._headers())
        with self._open(req, timeout=300, label="GET /download/range") as r:
            data = r.read()
        if len(data) != length:
            # 服务端会截到文件末尾, 但请求区间应该在范围内
            log.warning("range %s+%s 返回 %d 字节", start, length, len(data))
        return data
