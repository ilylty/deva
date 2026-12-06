# ============================================================
# deva 服务端 · Colab 一键部署
# 端口: 18080    Token: d3vA-c0l4b-18080
# 运行后往下看「Your deva tunnel URL」那行, 复制到本机 config 的 url
# ============================================================
import os, json, subprocess

DEVA_PORT   = 18080
DEVA_TOKEN  = "d3vA-c0l4b-18080"          # 客户端连接用的 token
DEVA_DIR    = "/content/deva"
REPO_RAW    = "https://raw.githubusercontent.com/ilylty/deva/main/deva-server"

# 1) 装依赖
subprocess.run("pip install -q fastapi uvicorn pydantic python-multipart",
               shell=True, check=True)

# 2) 下载服务端代码 (server.py + deva_server/ 整包)
#    服务端已拆包, 只拷 server.py 会启动失败。
import shutil
os.makedirs(DEVA_DIR, exist_ok=True)
shutil.rmtree(f"{DEVA_DIR}/deva_server", ignore_errors=True)      # 清旧包, 避免残留旧模块
shutil.rmtree(f"{DEVA_DIR}/envs", ignore_errors=True)             # 清可能损坏的旧 venv
os.makedirs(f"{DEVA_DIR}/deva_server", exist_ok=True)

# 包内模块清单 (新增模块需同步维护)
MODULES = [
    "__init__.py", "app.py", "responses.py",
    "infra/__init__.py", "infra/settings.py", "infra/paths.py", "infra/security.py",
    "infra/taskdb.py", "infra/procs.py", "infra/platform_info.py", "infra/logging_setup.py",
    "services/__init__.py", "services/tasks.py", "services/envs.py", "services/sync.py",
    "services/chunks.py", "services/files.py", "services/gpu.py", "services/sse.py",
    "routes/__init__.py", "routes/tasks.py", "routes/envs.py", "routes/sync.py",
    "routes/files.py",
]
subprocess.run(f"curl -sL -o server.py {REPO_RAW}/server.py",
               cwd=DEVA_DIR, shell=True, check=True)
for rel in MODULES:
    dest = f"{DEVA_DIR}/deva_server/{rel}"
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    subprocess.run(f"curl -sL -o {dest} {REPO_RAW}/deva_server/{rel}",
                   shell=True, check=True)

# 自检: 包能导入 (模块名拼错会在这里立刻暴露, 不用等启动失败)
chk = subprocess.run("python3 -c 'import server, deva_server.app'",
                     cwd=DEVA_DIR, shell=True, capture_output=True, text=True)
print("import self-check:", "OK" if chk.returncode == 0 else "FAIL\n" + chk.stderr[-800:])

# 3) 写 config.json (监听 0.0.0.0:18080)
config = {
    "token": DEVA_TOKEN,
    "host": "0.0.0.0",
    "port": DEVA_PORT,
    "work_root": f"{DEVA_DIR}/workspaces",
    "logs_dir": f"{DEVA_DIR}/logs",
    "db_path": f"{DEVA_DIR}/tasks.db",
    "manifests_dir": f"{DEVA_DIR}/manifests",
}
open(f"{DEVA_DIR}/config.json", "w").write(json.dumps(config, indent=2))

# 4) 后台启动服务端 (不要用 !python3 server.py, 会阻塞 notebook)
subprocess.Popen(f"python3 {DEVA_DIR}/server.py > {DEVA_DIR}/run.out 2>&1",
                 shell=True, start_new_session=True)
import time; time.sleep(3)
print(open(f"{DEVA_DIR}/run.out").read()[-800:])
