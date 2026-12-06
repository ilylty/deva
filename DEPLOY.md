# deva 部署文档

`deva` 是一套自建双端系统：**本机 CLI**（`deva`）经网络连接到 **设备A 上的服务端**（`server.py`），把脚本/命令下发到设备A 的算力（CPU/GPU）执行。不走 SSH、纯 CLI、无队列、无 Jupyter。

```
本机 (Termux / 任意有 Python 的机器)
   │  deva CLI  (urllib, 零依赖)
   │  HTTP + Bearer token
   ▼
设备A / 服务器  (FastAPI + uvicorn)
   └─ server.py  ── 执行脚本 / 命令 / 管理 venv 环境
```

---

## 1. 服务端部署

### 1.1 准备

- Python 3.10+（设备A/服务器）
- 一个监听端口（默认 `27404`）
- 一个 Bearer token（自行设定，本机与服务器需一致）

### 1.2 安装依赖

```bash
# 普通环境
python3 -m pip install fastapi uvicorn pydantic python-multipart

# Ubuntu 24.04 等 PEP 668 受管环境 (系统 pip 被锁) 需加 --break-system-packages
python3 -m pip install --break-system-packages fastapi uvicorn pydantic python-multipart

# 或建 venv 后用 venv 的 pip 安装 (推荐，不污染系统)
python3 -m venv /opt/deva-venv
/opt/deva-venv/bin/pip install fastapi uvicorn pydantic python-multipart
# 此时启动命令改为 /opt/deva-venv/bin/python /opt/deva/server.py
```

### 1.3 放置服务端文件

把 `deva-server/` 目录（含 `server.py`、`deva_server/` 包与 `config.json`）放到服务器，例如 `/opt/deva/`：

```
/opt/deva/
├── server.py        # 启动器（读配置 → build_app → uvicorn）
├── deva_server/     # 服务端代码包（必须与 server.py 同级）
│   ├── app.py
│   ├── routes/      # HTTP 端点
│   ├── services/    # 业务逻辑（任务/环境/同步/分片/文件/GPU）
│   └── infra/       # 配置/路径安全/鉴权/SQLite/进程/平台
├── config.json
├── workspaces/      # 各 workspace 的工作目录 (自动创建)
├── .upload_tmp/     # 分片上传临时块 (自动创建, 拼合后自清)
├── logs/            # 任务日志 (自动创建)
├── envs/            # venv 环境 (自动创建, 不被 sync 删除)
├── manifests/       # 同步清单 (自动创建)
└── deva-server.log  # 轮转日志
```

> 必须整包拷贝。只拷 `server.py` 会启动失败（旧版单文件已拆包）。

### 1.4 配置 `config.json`

```json
{
  "token": "d3vA-t0k3n-27404-2026",
  "host": "0.0.0.0",
  "port": 27404,
  "work_root": "/opt/deva/workspaces",
  "logs_dir": "/opt/deva/logs",
  "db_path": "/opt/deva/tasks.db",
  "manifests_dir": "/opt/deva/manifests"
}
```

| 字段 | 说明 |
|------|------|
| `token` | 鉴权 token，本机 `~/.deva/config.json` 必须一致 |
| `host` | 监听地址。`0.0.0.0` 允许外部连接；仅本机用 `127.0.0.1` |
| `port` | 监听端口 |
| `work_root` | workspace 根目录 |
| `logs_dir` | 任务 stdout 日志目录 |
| `db_path` | 任务状态 SQLite 路径 |
| `manifests_dir` | 同步清单目录 |

> 注意：`work_root` / `logs_dir` / `db_path` / `manifests_dir` 使用 `~` 会被展开为运行用户家目录；建议写绝对路径，避免与文件实际位置不一致。

### 1.5 启动（后台常驻）

```bash
# 直接启动
nohup python3 /opt/deva/server.py > /opt/deva/run.out 2>&1 &

# 若用 venv 安装
nohup /opt/deva-venv/bin/python /opt/deva/server.py > /opt/deva/run.out 2>&1 &

# 用 systemd (推荐生产) — 见附录 A
```

> 服务端含 Windows 支持（分支 `windows-support`）：Windows venv 用 `Scripts\python.exe`，命令经 `cmd /c` 执行，kill 走 `taskkill /T`，无需 bash。见下方 *1.7 Windows 服务端部署*。

启动后确认监听：

```bash
ss -ltnp | grep 27404
# LISTEN 0 2048 0.0.0.0:27404 ...
```

服务端日志写到 `run.out` 与 `deva-server.log`（5MB 轮转 ×3），排查问题时优先看这两个。

### 1.6 重启 / 停止

```bash
# 按 PID 精确停止 (不要用 pkill -f 'server.py', 会误杀运维 SSH 进程)
for p in $(pgrep -f 'server\.py'); do kill "$p"; done
sleep 1
nohup python3 /opt/deva/server.py > /opt/deva/run.out 2>&1 &
```

> 崩溃恢复：服务端启动时把 `running` 状态的历史任务标记为 `interrupted`，避免僵尸状态。

### 1.7 Colab 快速部署（一键代码块）

在 Google Colab 新建 notebook，**整段复制下面的代码块运行**，即可拉起 deva 服务端并通过 `cloudflared` 暴露公网地址。端口固定 `18080`，token 直接写在代码里（`d3vA-c0l4b-18080`）。

```python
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
```

> 说明：
> - Colab 运行时是临时的，重启后需重跑代码块；token 与端口已固定，本机配置一次即可。
> - 第 2 步用 `git clone --depth 1`（或已 clone 过则 `fetch` + `reset --hard`）拉整个仓库，
>   不再逐文件 curl。新增服务端模块无需改这段代码，且会打印实际 commit hash。
>   拉完跑一次 `import` 自检，缺文件立刻暴露。
> - 反复重跑安全: `reset --hard` + `clean -fdx` 会清掉旧模块，但保留 `envs/`、
>   `workspaces/`、`logs/`、`manifests/`、`tasks.db`、`config.json`、`run.out`。
> - **前台阻断运行**：最后一步用 `os.execv` 把当前进程替换成服务端，日志直接打在这个
>   单元格里。不会产生脱离单元格的后台进程，停止运行（或 Ctrl+C）即停止服务。
>   因为单元格被占用，隧道要另开一个单元格跑（见下方 cloudflared 块）。
> - **安全**：此 token 为示例值，生产请改成强随机串；Colab 公网暴露等于把机器执行权限交给持有 token 的人。

**第 2 个单元格：cloudflared 隧道（同样前台阻断）**

```python
# 单独一个单元格: 前台跑 cloudflared, 输出留在本单元格
# 拿到 https://xxx.trycloudflare.com 后填到本机 deva device add --url
import os, sys, subprocess

DEVA_PORT = 18080

if not os.path.exists("/content/cloudflared"):
    subprocess.run("curl -sL -o /content/cloudflared "
                   "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64",
                   shell=True, check=True)
    subprocess.run("chmod +x /content/cloudflared", shell=True, check=True)

# 临时隧道 (随机域名):
argv = ["/content/cloudflared", "tunnel", "--url", f"http://localhost:{DEVA_PORT}",
        "--no-autoupdate"]
# 具名隧道 (固定域名): 换成下面这行, 需先在 Colab 外部完成 cloudflared login 并拿 tunnel UUID
# argv = ["/content/cloudflared", "tunnel", "--url", f"http://localhost:{DEVA_PORT}",
#         "--no-autoupdate", "run", "<TUNNEL-UUID>"]

sys.stdout.flush()
os.execv(argv[0], argv)
```

> 两个单元格各占一个前台进程：停服务就停第 1 个单元格，断隧道就停第 2 个。
> 临时隧道每次重启域名都会变，拿到新地址后重跑本机
> `deva device add NAME --url ... --token ... --use`。

### 1.8 Windows 服务端部署

服务端在 `windows-support` 分支做了完整 Windows 适配：**不再依赖 bash / POSIX 进程组**。

| 能力 | Linux (main) | Windows (windows-support) |
|------|--------------|---------------------------|
| 进程隔离 | `start_new_session` + `os.killpg` | `CREATE_NEW_PROCESS_GROUP` + `taskkill /T /F` |
| shell 执行 | `bash -lc` | `cmd /c` |
| venv 目录 | `bin/python` / `lib/pythonX.Y/site-packages` | `Scripts/python.exe` / `Lib/site-packages` |
| GPU 查询 | `nvidia-smi` | `nvidia-smi`（Windows 也有） |
| OS 上报 | 简单 system | `/health` 上报 Windows 10/11 详情（ProductName + DisplayVersion + Build） |

```bash
# 1) 安装 Python 3.10+（勾选 Add to PATH）

# 2) 安装依赖
py -m pip install fastapi uvicorn pydantic python-multipart

# 3) 放置 deva-server/ 并写 config.json（用 Windows 路径）
# config.json 示例：
::
{
  "token": "d3vA-t0k3n-win-2026",
  "host": "0.0.0.0",
  "port": 27404,
  "work_root": "C:/deva/workspaces",
  "logs_dir": "C:/deva/logs",
  "db_path": "C:/deva/tasks.db",
  "manifests_dir": "C:/deva/manifests"
}

# 4) 启动
start "deva" /min py C:\deva\server.py
# 或前台: py C:\deva\server.py
```

可选：用 `nssm` 或计划任务把服务端做成 Windows 开机自启。暴露公网同样建议套 Cloudflare Tunnel。

> **注意**：`deva exec` 的命令在 Windows 上走 `cmd /c`，因此写 POSIX 语法（`echo $HOME`、`ls`）不会工作；请写 Windows 命令（`dir`、`echo %PATH%`）。`deva status` 会显示服务端是 Windows 10 / 11 及具体版本。
>
> 启动器参数（Linux/Windows 通用）：`python server.py [--config FILE] [--host H] [--port P] [--reload]`。

---

## 2. 客户端部署（本机）

### 2.1 安装

```bash
cd deva-client
pip install -e .        # 装成 `deva` 命令 (editable)
deva status             # 验证安装
```

客户端零第三方依赖，仅用 Python 标准库（urllib）。

### 2.2 多设备配置

配置存在 `~/.deva/config.json`，是一个**设备注册表**：

```json
{
  "active": "colab",
  "devices": {
    "colab": {"url": "https://a.trycloudflare.com", "token": "t1", "workspace": "bee", "sync_jobs": 8},
    "win":   {"url": "http://8.148.29.241:27404", "token": "t2", "workspace": "default"}
  }
}
```

每个设备字段：

| 字段 | 说明 |
|------|------|
| `url` | 服务端地址（含端口）。经 Tunnel 暴露时填隧道地址 |
| `token` | 必须与服务端 `config.json` 的 `token` 一致 |
| `workspace` | 默认 workspace 名 |
| `local_root` | `deva sync` 默认本地根目录 |
| `sync_jobs` | 该设备 sync 默认并发线程数 |
| `timeout` | 单请求超时秒数 |

用命令管理（不要手改文件）：

```bash
deva device add colab --url https://xxx --token T1 --workspace bee --jobs 8 --use
deva device add win --copy-from colab --workspace default   # 复制 url/token, 只改 workspace
deva device ls                                             # 带 * 的是当前 active
deva device use colab
deva device show colab
deva device check                                          # 逐个探活
deva device rm win
deva config set sync_jobs 16
```

设备选择优先级：

```
-d/--device NAME  >  项目 .deva/deva.toml  >  全局 active  >  唯一设备
```

`-d` 可写在子命令前后。`run`/`exec` 里 `--` 之后属于远端脚本：

```bash
deva -d colab status                      # 写在子命令前
deva status -d colab                      # 写在子命令后
deva run train.py -d gpu1 -- --epochs 5   # -d 归 deva
deva run train.py -- --seed 7 -d x        # -d 归脚本, deva 不解析
```

项目钉设备（进目录自动生效）：

```bash
mkdir -p .deva && echo 'device = "gpu1"' > .deva/deva.toml
```

> 老版扁平配置（顶层直接写 `url`/`token`/...）在读取时自动包成
> `devices["default"]`，不写盘、不丢字段；首次 `device add`/`use` 时落成新结构。

---

## 3. 命令速查

### 连通 / 状态
| 命令 | 说明 |
|------|------|
| `deva status` | 连通性 + 服务端版本 |
| `deva gpu` | GPU 状态（无 GPU 时提示） |

### 执行
| 命令 | 说明 |
|------|------|
| `deva run <script> [-- args]` | 异步提交脚本（用 `python` 解释器） |
| `deva exec "<shell cmd>"` | 前台同步执行 shell 命令（流式） |
| `deva run --env <name> <script>` | 在指定 venv 环境中运行脚本 |
| `deva run --gpu 0,1 <script>` | 限定 CUDA_VISIBLE_DEVICES |

### 任务 / 日志
| 命令 | 说明 |
|------|------|
| `deva ps [-a]` | 列出运行中的（或全部的）任务 |
| `deva logs <task_id> [-f] [-n N]` | 查日志，`-f` 流式跟随 |
| `deva kill <task_id>` | 取消任务（kill 整个进程组） |

### 文件
| 命令 | 说明 |
|------|------|
| `deva sync [--root DIR] [--ws NAME] [-j N]` | 本地 → 服务端单向镜像同步（并行） |
| `deva sync --chunk-threshold B --chunk-size B --retries N` | 大文件分片参数（默认 8MiB/4MiB/3 次） |
| `deva ls [path]` | 浏览服务端 workspace |
| `deva cat <path>` | 读服务端文件 |
| `deva fetch <remote> [local]` | 从服务端拉文件到本地 |
| `deva rm <path> [--yes]` | 删服务端文件 |

### 设备
| 命令 | 说明 |
|------|------|
| `deva device ls` | 列设备（`*` 为 active） |
| `deva device add NAME --url U --token T [--workspace W] [--jobs N] [--use]` | 注册设备 |
| `deva device add NAME --copy-from OTHER` | 复制已有设备的 url/token |
| `deva device use NAME` / `rm NAME` / `show NAME` / `check [NAME]` | 切换 / 删除 / 查看 / 探活 |
| `deva -d NAME <任意命令>` | 对指定设备执行 |

### 环境管理（venv）
| 命令 | 说明 |
|------|------|
| `deva env ls` | 列出所有 venv 环境 |
| `deva env create <name> [--python PY]` | 创建 venv |
| `deva env run <name> "<cmd>"` | 在环境中执行 shell 命令 |
| `deva pip <name> install <pkgs> [--extra "-r req.txt"]` | 装包 |
| `deva pip <name> uninstall <pkgs>` | 卸包 |
| `deva pip <name> show <pkgs>` | 查看包信息 |
| `deva pip <name> freeze` | 导出已装包清单 |

---

## 3.5 并行同步与分片上传

`deva sync` 是单向镜像（本地 → 远端），按 mtime+size 增量，并行传输：

```bash
deva sync                       # 用设备配置的 local_root
deva sync --root . --ws myjob
deva sync -j 16                 # 并发线程数
deva sync --retries 5           # 单块/单文件失败重试次数（默认 3, 指数退避）
```

超过阈值（默认 8MiB）的文件自动走分片，块大小默认 4MiB：

```bash
deva sync --chunk-threshold 8388608 --chunk-size 4194304
```

分片解决的问题：

| 场景 | 整文件单请求 | 分片并行 |
|---|---|---|
| 连接中途断 | 整个文件重传 | 只补缺块，可跨次续传 |
| GB 级文件 | 远端内存 / 反代体积限制 | 4MiB 流式落盘，无峰值内存 |
| 单块失败 | 整文件失败 | 该块退避重传，其它块照传 |
| 吞吐 | 单连接 | N 块并行 |

协议（客户端 `chunked.py` ↔ 服务端 `services/chunks.py`）：

```
POST   /sync/begin   登记, 返回 upload_id + 已收/缺失块 (断点续传)
POST   /sync/part    上传一块 (幂等, 重传覆盖)
GET    /sync/parts   查缺块
POST   /sync/finish  拼块落盘 → 更新 manifest
DELETE /sync/parts   放弃, 清临时块
```

- `upload_id` = SHA256(`workspace|path|size|chunk_size|mtime`)[:24]，所以重跑同一
  个 sync 天然续传；文件内容变了 mtime 变，自动换新 upload_id。
- 临时块放 `work_root` 同级 `.upload_tmp/<upload_id>/`，拼合成功后自动删除。
- 服务端按 workspace 分锁 + 原子写 manifest（临时文件 + `os.replace`）。原实现是
  「读 manifest → 改 → 写回」，并发上传会互相覆盖丢记录（下次又全量重传）。

> 调参建议：Cloudflare Tunnel 下 8 线程较稳；本地直连可试 `-j 16`。出现 429 /
> 连接重置时降到 `-j 4`。块越大越省请求数，但断线重传代价越高。

---

## 4. 环境管理（venv）使用流程

deva 用 **venv** 做环境隔离（兼容无 conda 的机器）。环境统一放在服务端 `work_root` 同级的 `envs/` 目录，**不会被 `deva sync` 误删**。

```bash
# 1. 建环境
deva env create torch213

# 2. 装依赖
deva pip torch213 install torch torchvision
#   或按 requirements
deva pip torch213 install - --extra "-r requirements.txt"   # 见下方说明

# 3. 在该环境跑脚本
deva sync                      # 先把脚本推上去
deva run --env torch213 train.py -- --epochs 10

# 4. 在环境里直接跑命令
deva env run torch213 "python -c 'import torch; print(torch.__version__)'"

# 5. 查看已装包
deva pip torch213 freeze
```

> `pip install` 的 `--extra` 用于传额外 pip 参数（如 `-r requirements.txt`、`-i <mirror>`）。
> 注意 `packages` 与 `--extra` 二选一或组合：`deva pip <name> install pkg1 pkg2 --extra "-i https://pypi.tuna.tsinghua.edu.cn/simple"`。

`run --env` / `exec --env` / `env run` 都会把该 venv 的 `bin/` 加到 `PATH` 前面，
使 `python` / `pip` 等指向 venv 内解释器。

---

## 5. 典型工作流（训练脚本）

```bash
# 本机
mkdir -p myproj && cd myproj
# 写 train.py ...

# 1. 准备环境（首次）
deva env create train
deva pip train install torch --extra "-i https://pypi.tuna.tsinghua.edu.cn/simple"

# 2. 推代码
deva sync --root .

# 3. 跑（GPU 机用 --gpu）
deva run --env train --gpu 0 train.py -- --data /data/xxx

# 4. 看日志
deva logs <task_id> -f

# 5. 拉结果
deva fetch outputs/model.pt
```

---

## 6. 故障排查

| 现象 | 可能原因 / 处理 |
|------|----------------|
| `HTTP 500: start failed: [Errno 2] No such file or directory: 'python'` | 服务器没有 `python` 命令（只有 `python3`）。最新版已改用 `sys.executable`，升级 `server.py` 即可 |
| `连接失败: timed out` | 检查服务端是否监听、端口/防火墙、token 是否匹配；偶发因 uvicorn 单 worker 繁忙，重试即可 |
| `unrecognized arguments` | 子命令参数写错，看 `deva <cmd> --help`（`fetch` 用位置参数，`rm` 需 `--yes`） |
| `非交互模式需 --yes 确认` | `deva rm` 加 `--yes` |
| `pip install` 被 PEP 668 拒绝 | 用 `--break-system-packages` 或 venv（见 1.2） |
| `env` 不存在 | 先 `deva env create`；`run --env` 指定的环境必须在服务端已建 |
| 日志不更新 / 进程卡死 | `deva kill <task_id>`；必要时服务端按 PID 重启（见 1.6） |

日志位置：
- 服务端：`/opt/deva/run.out`（启动输出）+ `/opt/deva/deva-server.log`（运行日志，轮转）
- 客户端：加 `-v` 看 DEBUG；加 `--log-file FILE` 落盘

---

## 附录 A：systemd 服务单元（生产推荐）

`/etc/systemd/system/deva.service`：

```ini
[Unit]
Description=deva server
After=network.target

[Service]
User=root
WorkingDirectory=/opt/deva
ExecStart=/opt/deva-venv/bin/python /opt/deva/server.py
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
```

```bash
systemctl daemon-reload
systemctl enable --now deva
journalctl -u deva -f
```

## 附录 B：安全提示

- token 是唯一的鉴权手段，**务必使用强随机值**，不要使用示例中的 token。
- `host: 0.0.0.0` + 公网 IP 会把服务端暴露到公网。生产建议：
  - 仅监听 `127.0.0.1`，前面套 Cloudflare Tunnel / 反向代理 + TLS；
  - 或加防火墙限制来源 IP。
- `deva exec` / `env run` 在服务端执行任意 shell 命令，等同于拥有该机器执行权限，token 泄露即失控。
