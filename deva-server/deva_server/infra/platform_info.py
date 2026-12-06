"""平台差异: shell 前缀 / 进程组参数 / 杀进程树 / venv 路径 / OS 详情。

所有操作系统差异集中于此, 业务代码不出现 ``if IS_WINDOWS``。
"""
import os
import platform
import subprocess
import time
from pathlib import Path

IS_WINDOWS = os.name == "nt"


# ---------- 子进程 ----------
def popen_kwargs() -> dict:
    """POSIX 独立会话; Windows 独立进程组 + 无控制台窗口。"""
    if IS_WINDOWS:
        return {
            "creationflags": (
                subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
            )
        }
    return {"start_new_session": True}


def shell_cmd_prefix() -> list:
    """shell 包装: POSIX bash -lc, Windows cmd /c。"""
    return ["cmd", "/c"] if IS_WINDOWS else ["bash", "-lc"]


def kill_proc_group(proc: subprocess.Popen, force: bool = False):
    """终止整个进程组/树 (POSIX killpg / Windows taskkill /T /F)。"""
    if proc.poll() is not None:
        return
    if IS_WINDOWS:
        try:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                           capture_output=True, timeout=15)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        return
    try:
        os.killpg(os.getpgid(proc.pid), 9 if force else 15)
        if not force:
            time.sleep(2)
            if proc.poll() is None:
                os.killpg(os.getpgid(proc.pid), 9)
    except ProcessLookupError:
        pass
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


# ---------- venv ----------
def venv_bin_dir(d: Path) -> str:
    return "Scripts" if IS_WINDOWS else "bin"


def venv_python(d: Path) -> Path:
    return d / venv_bin_dir(d) / ("python.exe" if IS_WINDOWS else "python")


def venv_site_packages(d: Path) -> Path | None:
    """venv 的 site-packages 目录; 结构不符合预期时返回 None。"""
    if IS_WINDOWS:
        sp = d / "Lib" / "site-packages"
        return sp if sp.exists() or True else None
    lib = d / "lib"
    if not lib.exists():
        return None
    subs = sorted(p for p in lib.iterdir() if p.is_dir())
    if not subs:
        return None
    return subs[0] / "site-packages"


# ---------- OS 详情 ----------
def platform_info() -> dict:
    """返回服务端 OS 详情。Windows 尽力区分 10/11。"""
    info = {
        "os": platform.system(),
        "release": platform.release(),
        "version": platform.version(),
        "machine": platform.machine(),
        "detail": platform.platform(),
    }
    if IS_WINDOWS:
        _fill_windows_info(info)
    else:
        info["os_detail"] = f"{info['os']} {info['release']} ({info['machine']})"
    return info


def _fill_windows_info(info: dict):
    try:
        rel, ver, sp, ptype = platform.win32_ver()
        info["release"] = rel or platform.release()
        info["win_ver"] = ver or ""
        info["service_pack"] = sp or ""
        info["product_type"] = ptype or ""
    except Exception:
        pass

    # 注册表里的 DisplayVersion/CurrentBuild 才能可靠区分 10 / 11
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as k:
            info["product_name"] = winreg.QueryValueEx(k, "ProductName")[0]
            for attr in ("DisplayVersion", "CurrentBuild", "UBR"):
                try:
                    info[attr] = str(winreg.QueryValueEx(k, attr)[0])
                except OSError:
                    pass
    except Exception:
        pass

    prod = info.get("product_name", "")
    dver = info.get("DisplayVersion", "")
    try:
        build = int(info.get("CurrentBuild", "0"))
    except (TypeError, ValueError):
        build = 0
    # build >= 22000 的 "Windows 10 x" 实际是 Windows 11
    if build >= 22000 and prod.startswith("Windows 10"):
        prod = "Windows 11" + prod[len("Windows 10"):]
    if not prod and info.get("release") == "10":
        prod = "Windows 10"
    info["os_detail"] = " ".join(x for x in (prod, dver) if x).strip()
