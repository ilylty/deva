from setuptools import find_packages, setup

setup(
    name="deva-client",
    version="0.3.0",
    description="远程 GPU/CPU 算力调度 CLI (多设备 · 并行同步 · 大文件分片)",
    packages=find_packages(),
    python_requires=">=3.9",
    entry_points={"console_scripts": ["deva=deva_client.cli:main"]},
)
