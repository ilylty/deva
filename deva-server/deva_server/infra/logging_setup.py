"""日志: 控制台 + 5MB x3 轮转文件。"""
import logging
import logging.handlers
from pathlib import Path

FMT = logging.Formatter(
    "%(asctime)s %(levelname)-5s [%(name)s] %(message)s", "%Y-%m-%d %H:%M:%S"
)


def setup_logging(log_file: Path | None = None, name: str = "deva") -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if logger.handlers:
        return logger
    sh = logging.StreamHandler()
    sh.setFormatter(FMT)
    logger.addHandler(sh)
    if log_file:
        try:
            fh = logging.handlers.RotatingFileHandler(
                Path(log_file), maxBytes=5_000_000, backupCount=3, encoding="utf-8"
            )
            fh.setFormatter(FMT)
            logger.addHandler(fh)
        except OSError:
            logger.warning("无法写入日志文件 %s, 仅输出到 stderr", log_file)
    return logger


def get_logger() -> logging.Logger:
    """各模块统一取 logger, 确保 setup_logging 已调过。"""
    return logging.getLogger("deva")
