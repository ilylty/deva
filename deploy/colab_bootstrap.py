# ============================================================
# deva 服务端 · Colab 一键部署
# 端口: 18080    Token: d3vA-c0l4b-18080
# 运行后往下看「Your deva tunnel URL」那行, 复制到本机 config 的 url
# ============================================================
import os, json, subprocess

DEVA_PORT   = 18080
DEVA_TOKEN  = "d3vA-c0l4b-18080"          # 客户端连接用的 token
DEVA_DIR    = "/content/deva"
REPO_URL    = "https://github.com/ilylty/deva.git"
REPO_REF    = "main"                       # 分支/标签/commit

# 1) 装依赖
subprocess.run("pip install -q fastapi uvicorn pydantic python-multipart",
               shell=True, check=True)

# 2) 用 git 拉代码 (整包, 不用 curl 逐文件下载)
#    已存在就 fetch + 强制切到目标 ref, 避免残留旧模块或本地改动。
def sh(cmd, cwd=None, check=True):
    r = subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True)
    if check and r.returncode != 0:
        print(r.stdout[-500:], r.stderr[-800:])
        raise SystemExit(f"command failed: {cmd}")
    return r

# 同一运行时反复重跑时, 清掉可能损坏的 venv
subprocess.run(f"rm -rf {DEVA_DIR}/envs", shell=True)

if os.path.isdir(f"{DEVA_DIR}/.git"):
    sh(f"git -C {DEVA_DIR} fetch --depth 1 origin {REPO_REF}")
    sh(f"git -C {DEVA_DIR} checkout -f FETCH_HEAD")
    sh(f"git -C {DEVA_DIR} reset --hard FETCH_HEAD")
    sh(f"git -C {DEVA_DIR} clean -fdx -e envs -e workspaces -e logs -e manifests "
       f"-e tasks.db -e config.json -e run.out -e '*.log'")
else:
    sh(f"rm -rf {DEVA_DIR}")
    sh(f"git clone --depth 1 --branch {REPO_REF} {REPO_URL} {DEVA_DIR}")

serv = f"{DEVA_DIR}/deva-server"
rev = sh(f"git -C {DEVA_DIR} rev-parse --short HEAD").stdout.strip()
print(f"repo: {REPO_URL}  ref={REPO_REF}  commit={rev}")

# 自检: 包能导入 (缺文件/拼错模块名会在这里立刻暴露)
chk = sh("python3 -c 'import server, deva_server.app'", cwd=serv, check=False)
print("import self-check:", "OK" if chk.returncode == 0 else "FAIL\n" + chk.stderr[-800:])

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

# 4) 后台启动服务端 (不要用 !python3 server.py, 会阻塞 notebook)
subprocess.Popen(f"python3 {serv}/server.py --config {serv}/config.json "
                 f"> {serv}/run.out 2>&1", shell=True, start_new_session=True)
import time; time.sleep(3)
print(open(f"{serv}/run.out").read()[-800:])
