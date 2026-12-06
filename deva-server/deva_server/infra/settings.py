"""配置: 从 config.json 读取并落地成不可变 Settings。"""
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

VERSION = "0.3.0"

EXAMPLE = {
    "token": "CHANGE_ME_TO_STRONG_RANDOM_TOKEN",
    "host": "0.0.0.0",
    "port": 8766,
    "work_root": "~/deva-server/workspaces",
    "logs_dir": "~/deva-server/logs",
    "db_path": "~/deva-server/tasks.db",
    "manifests_dir": "~/deva-server/manifests",
}


@dataclass(frozen=True)
class Settings:
    """一份不可变配置。所有路径已展开为绝对 Path。"""

    token: str
    host: str
    port: int
    work_root: Path
    logs_dir: Path
    db_path: Path
    manifests_dir: Path
    home: Path                      # server.py 所在目录, 用于默认日志位置
    extra: dict = field(default_factory=dict)

    # 派生目录: venv 放在 work_root 同级, 避免被 sync 镜像删除
    @property
    def envs_dir(self) -> Path:
        return self.work_root.parent / "envs"

    @property
    def log_file(self) -> Path:
        return self.home / "deva-server.log"

    def ensure_dirs(self):
        for d in (self.work_root, self.logs_dir, self.manifests_dir, self.envs_dir):
            d.mkdir(parents=True, exist_ok=True)


def _expand(v: str) -> Path:
    return Path(os.path.expanduser(v))


def load_settings(config_path: Path | None = None) -> Settings:
    """读 config.json。缺文件直接抛, 由启动器打印清晰错误。"""
    path = config_path or (Path(__file__).resolve().parent.parent / "config.json")
    raw = json.loads(Path(path).read_text())
    work_root = _expand(raw["work_root"])
    return Settings(
        token=raw["token"],
        host=raw.get("host", "127.0.0.1"),
        port=int(raw.get("port", 8766)),
        work_root=work_root,
        logs_dir=_expand(raw["logs_dir"]),
        db_path=_expand(raw["db_path"]),
        manifests_dir=_expand(raw.get("manifests_dir", str(work_root.parent / "manifests"))),
        home=Path(path).resolve().parent,
        extra={k: v for k, v in raw.items() if k not in EXAMPLE},
    )
