# ============================================================
# deva 服务端 · Colab 一键部署 (前台阻断)
# 端口: 18080    Token: d3vA-c0l4b-18080
# 本块内 os.execv 交出进程, 服务端直接占用本单元格输出 (Ctrl+C / 停止单元格 = 停服务)
# 起来后看输出里的「Your deva tunnel URL」, 复制到本机
# ============================================================
import os, json, subprocess, sys

DEVA_PORT   = 18080
DEVA_TOKEN  = "d3vA-c0l4b-18080"          # 客户端连接用的 token
DEVA_DIR    = "/content/deva"
REPO_URL    = "https://github.com/ilylty/deva.git"
REPO_REF    = "main"                       # 分支/标签/commit

def sh(cmd, cwd=None, check=True):
    r = subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True)
    if check and r.returncode != 0:
        print(r.stdout[-500:], r.stderr[-800:])
        raise SystemExit(f"command failed: {cmd}")
    return r

# 1) 装依赖
sh("pip install -q fastapi uvicorn pydantic python-multipart")

# 2) 用 git 拉代码 (整包, 不用 curl 逐文件)
subprocess.run(f"rm -rf {DEVA_DIR}/envs", shell=True)   # 同运行时重跑, 清可能损坏的 venv
if os.path.isdir(f"{DEVA_DIR}/.git"):
    sh(f"git -C {DEVA_DIR} fetch --depth 1 origin {REPO_REF}")
    sh(f"git -C {DEVA_DIR} reset --hard FETCH_HEAD")
    sh(f"git -C {DEVA_DIR} clean -fdx -e envs -e workspaces -e logs -e manifests "
       f"-e tasks.db -e config.json -e run.out -e '*.log'")
else:
    sh(f"rm -rf {DEVA_DIR}")
    sh(f"git clone --depth 1 --branch {REPO_REF} {REPO_URL} {DEVA_DIR}")

serv = f"{DEVA_DIR}/deva-server"
rev = sh(f"git -C {DEVA_DIR} rev-parse --short HEAD").stdout.strip()
print(f"repo: {REPO_URL}  ref={REPO_REF}  commit={rev}")

# 自检: 缺文件/拼错模块名立刻暴露, 不要等到 execv 之后才发现
chk = sh("python3 -c 'import server, deva_server.app'", cwd=serv, check=False)
if chk.returncode != 0:
    print("import self-check: FAIL\n" + chk.stderr[-1200:])
    raise SystemExit("服务端包导入失败, 已中止 (未启动)")

# 3) 写 config.json (监听 0.0.0.0:18080)
config = {
    "token": DEVA_TOKEN,
    "host": "0.0.0.0",
    "port": DEVA_PORT,
    "work_root": f"{serv}/workspaces",
    "logs_dir": f"{serv}/logs",
    "db_path": f"{serv}/tasks.db",
    "manifests_dir": f"{serv}/manifests",
}
open(f"{serv}/config.json", "w").write(json.dumps(config, indent=2))

# 4) 前台阻断启动: 用 execv 把当前进程换成服务端, 输出留在本单元格。
#    不用 Popen/start_new_session —— 后台进程会脱离单元格, 停止运行时杀不掉。
os.chdir(serv)
sys.stdout.flush(); sys.stderr.flush()
os.execv(sys.executable, [sys.executable, f"{serv}/server.py",
                          "--config", f"{serv}/config.json"])
