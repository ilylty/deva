"""向后兼容层: 老版本 ``deva_client.sync`` (load_ignore / is_ignored / scan)。

新版实现在 ``scan.py`` (本地扫描) 与 ``syncer.py`` (并行传输)。
"""
from .scan import IGNORE_FILE, is_ignored, load_ignore, scan

__all__ = ["IGNORE_FILE", "load_ignore", "is_ignored", "scan"]
