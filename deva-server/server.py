#!/usr/bin/env python3
"""deva-server 启动器。

只做三件事: 读配置 → 建 app → 启动 uvicorn。
业务代码在 deva_server/ 包里 (routes / services / infra 三层)。

运行 (在 deva-server 目录下):
    python server.py                    # 用同目录 config.json
    python server.py --config other.json
    uvicorn deva_server.app:app         # 需自行先调 load_settings
"""
import argparse
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from deva_server.infra.settings import load_settings, VERSION   # noqa: E402
from deva_server.infra.logging_setup import setup_logging, get_logger  # noqa: E402


def parse_args(argv=None):
    p = argparse.ArgumentParser(prog="deva-server", description="deva 远端算力调度服务端")
    p.add_argument("--config", metavar="FILE",
                   default=str(HERE / "config.json"),
                   help="配置文件路径 (默认 ./config.json)")
    p.add_argument("--host", help="覆盖配置里的 host")
    p.add_argument("--port", type=int, help="覆盖配置里的 port")
    p.add_argument("--reload", action="store_true", help="开发模式: 代码变更自动重载")
    p.add_argument("--version", action="version", version=f"deva-server {VERSION}")
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    cfg_path = Path(args.config)
    if not cfg_path.is_file():
        print(f"error: 配置文件不存在: {cfg_path}", file=sys.stderr)
        print("  参考 deva-server/config.json.example 建一份", file=sys.stderr)
        return 2

    settings = load_settings(cfg_path)
    setup_logging(settings.log_file)
    log = get_logger()

    host = args.host or settings.host
    port = args.port or settings.port

    import uvicorn
    if args.reload:
        # reload 模式: uvicorn 需要 import string 才能重建 app
        os.environ["DEVA_CONFIG"] = str(cfg_path.resolve())
        uvicorn.run("deva_server.app:create", host=host, port=port,
                    log_level="info", access_log=False, reload=True)
        return 0

    from deva_server.app import build_app
    app = build_app(settings)
    log.info("deva-server %s listening on %s:%s", VERSION, host, port)
    log.info("work_root=%s  logs_dir=%s  envs_dir=%s",
             settings.work_root, settings.logs_dir, settings.envs_dir)
    # access_log=False: 用我们自己的中间件记录, 避免重复
    uvicorn.run(app, host=host, port=port, log_level="info", access_log=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
