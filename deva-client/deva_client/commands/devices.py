"""device / config: 多设备注册表与单设备字段的增删改查。"""
import json

from .. import config
from ..console import LinePrinter
from ..errors import DevaError
from ..runtime import load_ctx

_SCALAR_KEYS = ("url", "token", "workspace", "local_root", "sync_jobs", "timeout")


def _mask(token: str) -> str:
    return f"{token[:4]}***" if token else "-"


def run_device(args, ctx) -> int:
    action = args.device_action
    printer = LinePrinter()

    if action == "ls":
        raw = config.load_raw()
        devs = config.devices(raw)
        if not devs:
            print(f"# {config.CONFIG_PATH}")
            print("(无设备, 用 `deva device add <name> <url> [token]` 注册)")
            return 0
        try:
            current = config.resolve_name(None, raw)
        except KeyError:
            current = None
        proj = config.project_device()
        print(f"# {config.CONFIG_PATH}")
        print(f"{'':2} {'name':<14} {'workspace':<22} {'jobs':<5} {'url':<40} token")
        for name in sorted(devs):
            d = devs[name]
            jobs = str(d.get("sync_jobs") or "-")
            mark = "*" if name == current else " "
            print(f"{mark:2} {name:<14} "
                  f"{(d.get('workspace') or 'default'):<22} {jobs:<5} "
                  f"{(d.get('url') or '-'):<40} {_mask(d.get('token') or '')}")
        if proj:
            print(f"\n  项目文件钉在: {proj}" + ("" if proj in devs else "  (未注册!)"))
        return 0

    if action == "add":
        name = args.name
        raw = config.load_raw()
        existing = config.devices(raw)
        if name in existing and not args.force:
            raise DevaError(f'设备 "{name}" 已存在, 用 --force 覆盖')
        updates = {}
        if args.url:
            updates["url"] = args.url
        if args.token:
            updates["token"] = args.token
        if args.workspace:
            updates["workspace"] = args.workspace
        if args.local_root:
            updates["local_root"] = args.local_root
        if args.jobs:
            updates["sync_jobs"] = args.jobs
        if not updates.get("url"):
            # 允许从已有设备复制 url (便于同机多 workspace 建多设备条目)
            base = existing.get(args.copy_from or "default") or {}
            if base.get("url"):
                updates["url"] = base["url"]
                updates.setdefault("token", base.get("token"))
            else:
                raise DevaError("device add 需要 --url (或 --copy-from <已注册设备>)")
        cur = config.save_device(name, updates)
        if args.use:
            config.use_device(name)
        print(f'已注册设备 "{name}": {cur.get("url")}  ws={cur.get("workspace") or "default"}')
        if len(config.devices()) == 1:
            print(f"  已设为默认设备 (active={name})")
        return 0

    if action == "rm":
        if not config.remove_device(args.name):
            raise DevaError(f'设备 "{args.name}" 不存在')
        print(f'已删除设备 "{args.name}"')
        return 0

    if action == "use":
        devs = config.use_device(args.name)
        print(f'当前设备 → "{args.name}"  ({devs[args.name].get("url")})')
        return 0

    if action == "show":
        name, cfg = config.resolve(args.name)
        out = dict(cfg)
        out["token"] = _mask(out.get("token") or "")
        out["device"] = name
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0

    if action == "check":
        # 逐个设备探活。devices 全部独立, 一台不通不影响其它。
        raw = config.load_raw()
        devs = config.devices(raw)
        if not devs:
            raise DevaError("没有已注册设备")
        names = [args.name] if args.name else sorted(devs)
        fail = 0
        for name in names:
            if name not in devs:
                printer.err(f"{name:<14} (未注册)")
                fail += 1
                continue
            try:
                probe_ctx = load_ctx(name)
                info = probe_ctx.transport.health().get("data") or {}
                pf = info.get("platform") or {}
                printer.out(f"{name:<14} ok    {info.get('version', '?')}  "
                            f"{pf.get('os_detail') or pf.get('os') or '?'}")
            except DevaError as e:
                printer.err(f"{name:<14} FAIL  {e}")
                fail += 1
        return 1 if fail else 0

    raise DevaError(f"未知 device 子命令: {action}")


def run_config(args, ctx) -> int:
    action = args.action or "show"
    if action == "path":
        print(config.CONFIG_PATH)
        return 0
    if action == "show":
        raw = config.load_raw()
        out = dict(raw)
        out.setdefault("devices", config.devices(raw))
        for d in out["devices"].values():
            if d.get("token"):
                d["token"] = _mask(d["token"])
        print(f"# {config.CONFIG_PATH}")
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0
    if action == "set":
        if not args.key or args.value is None:
            raise DevaError("usage: deva config set <key> <value>")
        if args.key not in _SCALAR_KEYS and args.key not in ("active",):
            raise DevaError(f"可设置字段: {', '.join(_SCALAR_KEYS + ('active',))}")
        if args.key == "active":
            config.use_device(args.value)
            print(f'active = {args.value}')
            return 0
        name, _ = config.resolve(args.device)
        cur = config.save_device(name, {args.key: args.value})
        print(f"set {args.key} = {args.value}  (device={name})")
        print(json.dumps(cur, indent=2, ensure_ascii=False))
        return 0
    raise DevaError(f"未知 config 子命令: {action}")
