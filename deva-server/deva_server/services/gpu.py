"""GPU 服务: 解析 nvidia-smi。"""
import subprocess

from ..infra.logging_setup import get_logger

log = get_logger()

FIELDS = "index,name,utilization.gpu,memory.used,memory.total,temperature.gpu"


def query_gpu() -> dict:
    """返回 {"gpus": [...], "error": str|None}。无 GPU 不算错误。"""
    try:
        out = subprocess.check_output(
            ["nvidia-smi", f"--query-gpu={FIELDS}", "--format=csv,noheader,nounits"],
            timeout=10,
        ).decode()
    except FileNotFoundError:
        log.debug("nvidia-smi not found")
        return {"gpus": [], "error": "nvidia-smi not found (device has no GPU?)"}
    except subprocess.CalledProcessError as e:
        log.warning("nvidia-smi failed: %s", e)
        return {"gpus": [], "error": f"nvidia-smi failed: {e}"}
    except subprocess.TimeoutExpired:
        log.warning("nvidia-smi timeout")
        return {"gpus": [], "error": "nvidia-smi timeout"}

    gpus = []
    for line in out.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 6:
            gpus.append({
                "index": parts[0], "name": parts[1], "util": parts[2],
                "mem_used": parts[3], "mem_total": parts[4], "temp": parts[5],
            })
    log.debug("gpu query ok, %d cards", len(gpus))
    return {"gpus": gpus, "error": None}
