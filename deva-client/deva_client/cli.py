"""deva CLI 入口: 只负责参数解析 + 分发, 不含业务逻辑。

设备选择:
    全局 ``-d/--device NAME`` 可写在子命令前后, 优先级:
    --device > 项目内 .deva/deva.toml > 全局 active > 唯一设备
"""
import argparse
import logging
import sys

from . import config, runtime
from .commands import devices, envs, exec as exec_cmd, files, remote_info, sync, tasks
from .errors import DevaError

log = logging.getLogger("deva.cli")

# 各设备配置里 device 字段的唯一真相来源见 config.DEVICE_DEFAULTS;
# 这里只提供 CLI 默认值, 便于 argparse 帮助文本。
PROG = "deva"


def _add_device_flag(p: argparse.ArgumentParser, default=argparse.SUPPRESS):
    # 顶层与子命令都注册 SUPPRESS 默认值, 否则子命令会把顶层的 -d 覆盖成 None
    p.add_argument("-d", "--device", metavar="NAME", default=default,
                   help="设备名 (默认: 项目 .deva/deva.toml > 全局 active)")


# ---------- 子命令注册 ----------
def _register(sub):
    # --- 设备 / 配置 (自带 ctx 逻辑, 不需要 transport) ---
    sp = sub.add_parser("device", help="多设备: ls/add/rm/use/show/check")
    dsub = sp.add_subparsers(dest="device_action", required=True)

    d = dsub.add_parser("ls", help="列出所有设备")
    d.set_defaults(func=devices.run_device)

    d = dsub.add_parser("add", help="注册设备")
    d.add_argument("name", help="设备名 (自定义标识, 如 colab / win / gpu1)")
    d.add_argument("--url", help="服务端地址, 如 https://xxx.trycloudflare.com")
    d.add_argument("--token", help="Bearer token")
    d.add_argument("--workspace", help="默认 workspace")
    d.add_argument("--local-root", dest="local_root", help="sync 默认本地根目录")
    d.add_argument("--jobs", type=int, help="该设备 sync 默认并发线程数")
    d.add_argument("--copy-from", dest="copy_from", metavar="NAME",
                   help="从已注册设备复制 url/token")
    d.add_argument("--force", action="store_true", help="覆盖已存在设备")
    d.add_argument("--use", action="store_true", help="注册后设为 active")
    d.set_defaults(func=devices.run_device)

    d = dsub.add_parser("rm", help="删除设备")
    d.add_argument("name")
    d.set_defaults(func=devices.run_device)

    d = dsub.add_parser("use", help="设为全局 active 设备")
    d.add_argument("name")
    d.set_defaults(func=devices.run_device)

    d = dsub.add_parser("show", help="显示某设备完整配置 (token 打码)")
    d.add_argument("name", nargs="?")
    d.set_defaults(func=devices.run_device)

    d = dsub.add_parser("check", help="逐个探活 (互不影响)")
    d.add_argument("name", nargs="?")
    d.set_defaults(func=devices.run_device)

    sp = sub.add_parser("config", help="查看/编辑配置")
    sp.add_argument("action", nargs="?", choices=["show", "set", "path"], default="show")
    sp.add_argument("key", nargs="?", help="url|token|workspace|local_root|sync_jobs|timeout|active")
    sp.add_argument("value", nargs="?")
    _add_device_flag(sp)
    sp.set_defaults(func=devices.run_config)

    # --- 状态 ---
    sp = sub.add_parser("status", help="连通性 + 服务端版本 + OS 信息")
    _add_device_flag(sp)
    sp.set_defaults(func=remote_info.run_status)

    sp = sub.add_parser("gpu", help="GPU 状态 (nvidia-smi)")
    _add_device_flag(sp)
    sp.set_defaults(func=remote_info.run_gpu)

    # --- 执行 ---
    sp = sub.add_parser("run", help="异步提交脚本")
    sp.add_argument("script", help="脚本路径 (相对 workspace)")
    sp.add_argument("--env", help="venv 环境名")
    sp.add_argument("--gpu", help="CUDA_VISIBLE_DEVICES, 如 0 或 0,1")
    sp.add_argument("--cwd", default=".", help="工作目录 (相对 workspace, 默认 .)")
    sp.add_argument("script_args", nargs=argparse.REMAINDER, help="脚本参数, 用 -- 分隔")
    _add_device_flag(sp)
    sp.set_defaults(func=exec_cmd.run_run)

    sp = sub.add_parser("exec", help="前台同步执行 shell 命令 (流式)")
    sp.add_argument("script", help="shell 命令")
    sp.add_argument("--env", help="venv 环境名")
    sp.add_argument("--gpu", help="CUDA_VISIBLE_DEVICES, 如 0")
    sp.add_argument("--cwd", default=".", help="工作目录 (相对 workspace)")
    sp.add_argument("script_args", nargs=argparse.REMAINDER, help="附加参数, 用 -- 分隔")
    _add_device_flag(sp)
    sp.set_defaults(func=exec_cmd.run_exec)

    # --- 任务 ---
    sp = sub.add_parser("ps", help="列任务")
    sp.add_argument("-a", "--all", action="store_true", help="全部任务 (默认只看 running)")
    _add_device_flag(sp)
    sp.set_defaults(func=tasks.run_ps)

    sp = sub.add_parser("logs", help="查任务日志")
    sp.add_argument("task_id")
    sp.add_argument("-n", "--tail", type=int, default=0, help="尾部 N 行 (0=全部)")
    sp.add_argument("-f", "--follow", action="store_true", help="流式跟随直到任务结束")
    _add_device_flag(sp)
    sp.set_defaults(func=tasks.run_logs)

    sp = sub.add_parser("kill", help="取消任务")
    sp.add_argument("task_id")
    _add_device_flag(sp)
    sp.set_defaults(func=tasks.run_kill)

    # --- 文件 ---
    sp = sub.add_parser("sync", help="本地 → 远端单向镜像同步 (并行 + 大文件分片)")
    sp.add_argument("--root", help="本地根目录 (默认设备配置 local_root)")
    sp.add_argument("--ws", dest="ws", help="workspace 名 (覆盖设备配置)")
    sp.add_argument("-j", "--jobs", type=int,
                    help="并发线程数 (默认设备配置 sync_jobs)")
    sp.add_argument("--timeout", type=float, default=600.0,
                    help="单请求超时秒数 (默认 600)")
    sp.add_argument("--chunk-threshold", dest="chunk_threshold", type=int,
                    metavar="BYTES",
                    help="超过该大小走分片上传 (默认 8MiB)")
    sp.add_argument("--chunk-size", dest="chunk_size", type=int, metavar="BYTES",
                    help="分片块大小 (默认 4MiB)")
    sp.add_argument("--retries", type=int, metavar="N",
                    help="单块/单文件失败重试次数 (默认 3)")
    _add_device_flag(sp)
    sp.set_defaults(func=sync.run_sync)

    sp = sub.add_parser("ls", help="浏览远端 workspace 目录")
    sp.add_argument("path", nargs="?", default=".", help="相对 workspace 的路径")
    _add_device_flag(sp)
    sp.set_defaults(func=files.run_ls)

    sp = sub.add_parser("cat", help="读远端文件内容")
    sp.add_argument("path", help="相对 workspace 的文件路径")
    _add_device_flag(sp)
    sp.set_defaults(func=files.run_cat)

    sp = sub.add_parser("fetch", help="从远端拉文件/目录到本地 (大文件分块并行)")
    sp.add_argument("remote_path", help="相对 workspace 的远端路径")
    sp.add_argument("local_path", nargs="?", help="本地保存路径 (默认同名)")
    sp.add_argument("-j", "--jobs", type=int, help="分块下载并发线程数 (默认设备配置)")
    sp.add_argument("--chunk-threshold", dest="chunk_threshold", type=int, metavar="BYTES",
                    help="超过该大小走分块并行下载 (默认 8MiB)")
    sp.add_argument("--chunk-size", dest="chunk_size", type=int, metavar="BYTES",
                    default=4 * 1024 * 1024, help="分块大小 (默认 4MiB)")
    sp.add_argument("--retries", type=int, default=3, metavar="N",
                    help="单块重试次数 (默认 3)")
    sp.add_argument("--timeout", type=float, default=600.0, help="单请求超时秒数")
    _add_device_flag(sp)
    sp.set_defaults(func=files.run_fetch)

    sp = sub.add_parser("rm", help="删远端文件/目录")
    sp.add_argument("path", help="相对 workspace 的路径")
    sp.add_argument("--yes", "-y", action="store_true", help="跳过确认")
    _add_device_flag(sp)
    sp.set_defaults(func=files.run_rm)

    # --- 环境 ---
    sp = sub.add_parser("env", help="环境管理 (venv)")
    env_sub = sp.add_subparsers(dest="env_action", required=True)
    e = env_sub.add_parser("ls", help="列出所有环境")
    _add_device_flag(e)
    e.set_defaults(func=envs.run_env)
    e = env_sub.add_parser("create", help="创建 venv 环境")
    e.add_argument("name", help="环境名")
    e.add_argument("--python", help="指定 python 解释器 (默认服务端 sys.executable)")
    _add_device_flag(e)
    e.set_defaults(func=envs.run_env)
    e = env_sub.add_parser("run", help="在环境中执行 shell 命令 (流式)")
    e.add_argument("name", help="环境名")
    e.add_argument("cmd", help="shell 命令")
    e.add_argument("--cwd", default=".", help="工作目录 (相对 workspace)")
    _add_device_flag(e)
    e.set_defaults(func=envs.run_env)

    sp = sub.add_parser("pip", help="在指定环境中管理 pip 包 (流式)")
    sp.add_argument("name", help="环境名")
    sp.add_argument("action", choices=["install", "uninstall", "show", "freeze"], help="操作")
    sp.add_argument("packages", nargs="*", help="包名 (install/uninstall/show)")
    sp.add_argument("--extra", help="额外 pip 参数, 如 '-r requirements.txt'")
    _add_device_flag(sp)
    sp.set_defaults(func=envs.run_pip)


def build_parser() -> argparse.ArgumentParser:
    # 统一帮助措辞: 选项值一律用 NAME/PATH 占位符, 与 -d/--device NAME 一致
    p = argparse.ArgumentParser(
        prog=PROG,
        description="远程 GPU/CPU 算力调度 CLI (支持多设备)",
        epilog=(
            "设备选择: deva -d NAME <cmd> 或 deva <cmd> -d NAME\n"
            "  优先级 --device > 项目 .deva/deva.toml > 全局 active > 唯一设备\n"
            "常用: deva device ls | deva device add NAME --url URL --token T "
            "| deva device use NAME | deva device check"
        ),
    )
    p.add_argument("-v", "--verbose", action="store_true", help="详细日志 (DEBUG, 输出到 stderr)")
    p.add_argument("--log-file", metavar="FILE", help="日志写入文件 (append, DEBUG 级)")
    # 顶层 -d/--device
    _add_device_flag(p)
    sub = p.add_subparsers(dest="cmd", required=True)
    _register(sub)
    return p


def _setup_logging(verbose: bool, log_file: str | None):
    """默认 WARNING(只警告/错误) 到 stderr, 不污染 stdout 命令输出。"""
    level = logging.DEBUG if verbose else logging.WARNING
    fmt = logging.Formatter(
        "%(asctime)s %(levelname)-5s [%(name)s] %(message)s", "%Y-%m-%d %H:%M:%S"
    )
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    root.handlers.clear()
    sh = logging.StreamHandler()
    sh.setLevel(level)
    sh.setFormatter(fmt)
    root.addHandler(sh)
    if log_file:
        fh = logging.FileHandler(log_file, encoding="utf-8")
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(fmt)
        root.addHandler(fh)


def _split_argv(argv: list) -> tuple[list, list]:
    """在第一个 ``--`` 处切开原始 argv。返回 (head, tail), 两者都不含 ``--``。"""
    if "--" in argv:
        i = argv.index("--")
        return argv[:i], argv[i + 1:]
    return list(argv), []


def _extract_device(argv: list) -> tuple[str | None, list]:
    """从**原始** argv 里抽出 -d/--device NAME。

    为什么用原始 argv 而不是解析后的 script_args: run/exec 的 script_args 是
    argparse.REMAINDER, 会吃掉尾部的 -d, 且第一个 ``--`` 已被 argparse 剥掉,
    导致无法区分 ``deva run t.py -d win -- -d remote`` 里两个 -d 的归属。
    在原始 argv 上按 ``--`` 划分后无歧义:

        -- 之前 (head): 属于 deva, 可含 -d
        -- 之后 (tail): 原样透传给远端脚本

    多个 -d 取最后一个。返回 (device, 处理后的 argv)。
    """
    head, tail = _split_argv(argv)
    device = None
    out, i = [], 0
    while i < len(head):
        a = head[i]
        if a in ("-d", "--device") and i + 1 < len(head):
            device = head[i + 1]
            i += 2
            continue
        if a.startswith("--device="):
            device = a.split("=", 1)[1]
            i += 1
            continue
        out.append(a)
        i += 1
    # 去掉 ``--`` 分隔符本身: 它只用于告诉 deva「后面是远端参数」
    return device, out + tail


def main(argv=None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    device, raw = _extract_device(raw)
    args = build_parser().parse_args(raw)
    _setup_logging(getattr(args, "verbose", False), getattr(args, "log_file", None))

    # 顶层 -d 用 SUPPRESS 注册, 子命令的同名参数会覆盖它; 这里合并两处来源
    device = device or getattr(args, "device", None)
    log.debug("deva start: cmd=%s device=%s", args.cmd, device)

    try:
        ctx = runtime.load_ctx(device)
    except DevaError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    # sync 允许用 --ws 覆盖设备配置
    ws = getattr(args, "ws", None)
    if ws:
        ctx.cfg = dict(ctx.cfg, workspace=ws)

    try:
        rc = args.func(args, ctx)
    except DevaError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except KeyError as e:
        print(f"error: {e.args[0] if e.args else e}", file=sys.stderr)
        return 1
    except BrokenPipeError:
        return 0
    except KeyboardInterrupt:
        return 130
    return int(rc or 0)


if __name__ == "__main__":
    sys.exit(main())


if __name__ == "__main__":
    sys.exit(main())
