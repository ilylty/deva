"""客户端配置: 多设备注册表 + 设备选择。

配置分两层, 互不阻塞并行使用:

1. 全局文件 ``~/.deva/config.json``
   设备注册表。每个设备一份 url/token/workspace/local_root/sync_jobs。

       {
         "active": "colab",
         "devices": {
           "colab": {"url": "...", "token": "...", "workspace": "bee", "sync_jobs": 8},
           "win":   {"url": "...", "token": "...", "workspace": "default"}
         }
       }

2. 项目文件 ``<project>/.deva/deva.toml``
   把一个仓库钉到某台设备, 进目录就用它。格式极简:

       device = "colab"

向后兼容: 老版扁平结构 (顶层直接是 url/token/...) 会在读取时自动包成
``devices["default"]``, 不写盘、不丢字段。
"""
import json
import os
import threading
from pathlib import Path

CONFIG_PATH = Path("~/.deva/config.json").expanduser()
PROJECT_FILE = Path(".deva/deva.toml")
PROJECT_FILE_NAME = "deva.toml"

# 找不到任何设备时用的占位 (与服务端 config.json.example 对齐)
DEVICE_DEFAULTS = {
    "url": "http://127.0.0.1:8766",
    "token": "deva-secret-change-me",
    "workspace": "default",
    "local_root": ".",
    "sync_jobs": None,     # None → 用 cli.DEFAULT_SYNC_JOBS
    "timeout": None,       # None → 用 Transport 默认
}

# 老版扁平结构的字段集 (用于识别与迁移)
_LEGACY_KEYS = ("url", "token", "workspace", "local_root")

_WRITE_LOCK = threading.Lock()


# ---------- 原始读写 ----------
def load_raw() -> dict:
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text())
        except Exception:
            # 配置损坏不应让命令直接崩: 当作空配置, 由调用方报错提示
            return {}
    return {}


def save_raw(raw: dict):
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _WRITE_LOCK:
        CONFIG_PATH.write_text(json.dumps(raw, indent=2, ensure_ascii=False))
    try:
        os.chmod(CONFIG_PATH, 0o600)
    except OSError:
        pass


# ---------- 设备视图 ----------
def device_names(raw: dict | None = None) -> list[str]:
    return sorted(devices(raw or load_raw()).keys())


def devices(raw: dict | None = None) -> dict:
    """返回 {name: {url,token,...}}, 老版扁平配置包成 "default"。"""
    raw = raw if raw is not None else load_raw()
    devs = raw.get("devices")
    if isinstance(devs, dict) and devs:
        out = {}
        for name, d in devs.items():
            merged = dict(DEVICE_DEFAULTS)
            merged.update(d or {})
            out[name] = merged
        return out
    # 老版扁平结构
    if any(k in raw for k in _LEGACY_KEYS):
        merged = dict(DEVICE_DEFAULTS)
        merged.update({k: raw[k] for k in _LEGACY_KEYS if k in raw})
        for k in ("sync_jobs", "timeout"):
            if k in raw:
                merged[k] = raw[k]
        return {"default": merged}
    return {}


def project_device(start: Path | None = None) -> str | None:
    """向上查找 .deva/deva.toml, 返回里面钉的设备名。"""
    p = (start or Path.cwd()).resolve()
    for d in (p, *p.parents):
        f = d / ".deva" / PROJECT_FILE_NAME
        if f.is_file():
            try:
                for line in f.read_text().splitlines():
                    line = line.split("#", 1)[0].strip()
                    if "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    if k.strip() == "device":
                        v = v.strip().strip('"').strip("'")
                        if v:
                            return v
            except OSError:
                return None
            return None
    return None


def active_device(raw: dict | None = None) -> str | None:
    raw = raw if raw is not None else load_raw()
    return raw.get("active") or None


def resolve_name(requested: str | None = None, raw: dict | None = None) -> str | None:
    """设备选择优先级: --device > 项目文件 > 全局 active > 唯一设备 > "default"。"""
    raw = raw if raw is not None else load_raw()
    devs = devices(raw)
    if not devs:
        return None
    for cand in (requested, project_device(), active_device(raw)):
        if cand:
            if cand not in devs:
                raise KeyError(
                    f'设备 "{cand}" 未注册。已注册: {", ".join(sorted(devs)) or "(无)"}'
                    f'  → deva device add {cand} <url> <token>'
                )
            return cand
    if len(devs) == 1:
        return next(iter(devs))
    if "default" in devs:
        return "default"
    raise KeyError(
        f'存在多台设备且未指定: {", ".join(sorted(devs))}'
        "  → 用 -d/--device 或 `deva device use <name>` 或项目内 .deva/deva.toml"
    )


def resolve(requested: str | None = None) -> tuple[str, dict]:
    """返回 (设备名, 已补默认值的完整配置)。"""
    raw = load_raw()
    name = resolve_name(requested, raw)
    if name is None:
        # 无任何配置: 回落到占位默认, 让命令报出真实的连接错误
        return "default", dict(DEVICE_DEFAULTS)
    return name, devices(raw)[name]


# ---------- 写操作 ----------
def save_device(name: str, updates: dict) -> dict:
    """新增/修改设备字段。自动把老版扁平结构迁移成注册表。"""
    if not name or "/" in name or name.startswith("."):
        raise ValueError(f"非法设备名: {name}")
    raw = load_raw()
    devs = devices(raw)
    cur = {k: v for k, v in (devs.get(name) or {}).items() if v is not None}
    for k, v in updates.items():
        if v is None:
            cur.pop(k, None)
        else:
            cur[k] = v
    devs[name] = cur
    raw["devices"] = devs
    for k in _LEGACY_KEYS:      # 迁移后清掉扁平字段, 避免两套并存
        raw.pop(k, None)
    # active 只在缺失时补: 老配置迁移时优先沿用 default, 不抢用户刚建的设备
    if not raw.get("active"):
        raw["active"] = "default" if "default" in devs else name
    save_raw(raw)
    return cur


def remove_device(name: str) -> bool:
    raw = load_raw()
    devs = devices(raw)
    if name not in devs:
        return False
    devs.pop(name)
    raw["devices"] = devs
    if raw.get("active") == name:
        raw["active"] = sorted(devs)[0] if devs else None
    save_raw(raw)
    return True


def use_device(name: str) -> dict:
    raw = load_raw()
    devs = devices(raw)
    if name not in devs:
        raise KeyError(f'设备 "{name}" 未注册。已注册: {", ".join(sorted(devs)) or "(无)"}')
    raw["devices"] = devs
    raw["active"] = name
    for k in _LEGACY_KEYS:
        raw.pop(k, None)
    save_raw(raw)
    return devs


# ---------- 兼容旧 API (老代码/脚本可能直接调这些) ----------
def load() -> dict:
    """旧版单设备接口: 返回当前选中设备的扁平配置 (含 url/token/workspace/local_root)。"""
    _, cfg = resolve()
    out = dict(cfg)
    out["device"] = resolve_name()
    return out


def save(cfg: dict):
    """旧版接口: 写回当前设备。"""
    raw = load_raw()
    try:
        name = resolve_name(cfg.get("device"), raw)
    except KeyError:
        name = cfg.get("device") or raw.get("active") or "default"
    save_device(name, {k: v for k, v in cfg.items() if k != "device"})


def set_key(key: str, value: str) -> dict:
    """旧版接口: deva config set <key> <value>。"""
    raw = load_raw()
    name = resolve_name(None, raw) or "default"
    save_device(name, {key: value})
    return load()
