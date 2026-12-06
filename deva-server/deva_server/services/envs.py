"""venv 环境服务: 创建 / 列举 / python 解析 / pip 操作。"""
import os
import subprocess
import sys
from pathlib import Path

from ..infra.logging_setup import get_logger
from ..infra.platform_info import IS_WINDOWS, venv_python, venv_site_packages

log = get_logger()


class EnvError(Exception):
    pass


class EnvService:
    def __init__(self, envs_dir: Path):
        self.envs_dir = envs_dir
        self.envs_dir.mkdir(parents=True, exist_ok=True)

    # ---------- 校验 ----------
    def env_dir(self, name: str) -> Path:
        # 防路径注入: 仅允许简单名称
        if not name or "/" in name or "\\" in name or name.startswith("."):
            raise EnvError("非法环境名")
        return self.envs_dir / name

    def python(self, name: str) -> Path:
        d = self.env_dir(name)
        cand = venv_python(d)
        if not cand.exists():
            raise EnvError(f"环境 {name} 不存在或未初始化")
        return cand

    def exists(self, name: str) -> bool:
        try:
            return venv_python(self.env_dir(name)).exists()
        except EnvError:
            return False

    # ---------- 列举 ----------
    def list(self) -> list:
        out = []
        if not self.envs_dir.exists():
            return out
        for d in sorted(self.envs_dir.iterdir()):
            if not d.is_dir():
                continue
            py = venv_python(d)
            info = {"name": d.name, "exists": py.exists()}
            if py.exists():
                info["python"] = self._python_version(py)
                info["packages"] = self._count_packages(py)
            out.append(info)
        return out

    @staticmethod
    def _python_version(py: Path) -> str:
        try:
            return subprocess.check_output(
                [str(py), "--version"], stderr=subprocess.STDOUT, timeout=10
            ).decode().strip()
        except Exception as e:
            return f"(error: {e})"

    @staticmethod
    def _count_packages(py: Path):
        try:
            out = subprocess.check_output(
                [str(py), "-m", "pip", "freeze"], stderr=subprocess.DEVNULL, timeout=30
            ).decode()
            return len([l for l in out.splitlines() if l.strip()])
        except Exception:
            return None

    # ---------- 创建 ----------
    def create(self, name: str, python: str | None = None) -> dict:
        d = self.env_dir(name)
        if d.exists():
            raise EnvError(f"环境 {name} 已存在")
        py = python or sys.executable
        log.info("create env=%s python=%s", name, py)
        # ensurepip 在部分环境 (Colab) 会失败, 但 venv 目录已生成, 不中断
        try:
            subprocess.run([py, "-m", "venv", str(d)], timeout=300,
                           capture_output=True, text=True, check=True)
        except subprocess.CalledProcessError as e:
            log.warning("venv ensurepip 失败 (继续, 稍后注入 pip): %s", e.stderr or e)
        except subprocess.TimeoutExpired:
            raise EnvError("venv 创建超时")

        if not self._ensure_pip(d):
            raise EnvError("venv 创建失败: 无法在环境中安装 pip")
        try:
            subprocess.run([str(venv_python(d)), "-m", "pip", "install", "--upgrade", "pip"],
                           capture_output=True, text=True, timeout=120)
        except Exception:
            pass
        return {"name": name, "python": py, "dir": str(d)}

    def _ensure_pip(self, d: Path) -> bool:
        """确保 venv 内有 pip: 先用自身, 没有则用系统 pip 注入。"""
        py = venv_python(d)
        try:
            subprocess.run([str(py), "-m", "pip", "--version"], capture_output=True,
                           text=True, timeout=30, check=True)
            return True
        except Exception:
            pass
        sp = venv_site_packages(d)
        if sp is None:
            return False
        sp.mkdir(parents=True, exist_ok=True)
        try:
            subprocess.run(
                [sys.executable, "-m", "pip", "install", "--target", str(sp), "pip"],
                capture_output=True, text=True, timeout=300, check=True,
            )
            log.info("venv %s: 用系统 pip 注入 pip 到 %s", d.name, sp)
            return True
        except Exception as e:
            log.warning("venv %s 注入 pip 失败: %s", d.name, e)
            return False

    # ---------- pip ----------
    def pip_cmd(self, name: str, action: str, packages: list, extra: str | None) -> tuple:
        """返回 (python, [pip 参数], cwd)。"""
        py = self.python(name)
        parts = _pip_args(action, packages, extra)
        return py, parts, self.env_dir(name)

    def venv_env(self, name: str, base: dict) -> dict:
        """把 venv 的 bin/Scripts 前置到 PATH, 并设 VIRTUAL_ENV。"""
        from ..infra.platform_info import venv_bin_dir
        d = self.env_dir(name)
        env = dict(base)
        env["PATH"] = str(d / venv_bin_dir(d)) + os.pathsep + env.get("PATH", "")
        env["VIRTUAL_ENV"] = str(d)
        return env


def _pip_args(action: str, packages: list, extra: str | None) -> list:
    if action == "install":
        if not packages and not extra:
            raise EnvError("install 需指定 packages 或 extra")
        parts = ["install"] + list(packages)
        if extra:
            parts += extra.split()
        return parts
    if action == "uninstall":
        if not packages:
            raise EnvError("uninstall 需指定 packages")
        return ["uninstall", "-y"] + list(packages)
    if action == "show":
        if not packages:
            raise EnvError("show 需指定 packages")
        return ["show"] + list(packages)
    if action == "freeze":
        return ["freeze"]
    raise EnvError(f"未知 action: {action}")
