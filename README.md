# deva

远程 GPU/CPU 算力调度：本机 CLI → 网络 → 设备上的 deva-server，把脚本/命令下发到远端执行。
不走 SSH、零第三方依赖（客户端）、无队列、无 Jupyter。

```
本机 deva CLI ──HTTP + Bearer token──→ deva-server (FastAPI + uvicorn)
   │                                      └─ 执行脚本 / shell / 管理 venv / 同步文件
   └─ 多设备: 一个 CLI 管 N 台机器，-d NAME 选设备
```

## 目录结构

```
deva/
├── deva-client/
│   ├── setup.py
│   └── deva_client/
│       ├── transport.py   # 纯 HTTP，只认 URL+token，无全局状态（可并发造实例）
│       ├── config.py      # 多设备注册表 + 设备选择（含老配置自动迁移）
│       ├── runtime.py     # 一次命令的设备上下文（Ctx），负责造 transport
│       ├── scan.py        # 本地扫描 + .devaignore（纯函数）
│       ├── syncer.py      # 并行同步引擎（线程池 + 分片分流 + 重试）
│       ├── chunked.py     # 大文件分片：切块 / 并行 / 断点续传 / 单块重试
│       ├── console.py     # 线程安全行输出 + SSE 解码
│       ├── errors.py
│       ├── commands/      # 每个子命令一个模块，签名 run(args, ctx)
│       │   ├── remote_info.py   # status / gpu
│       │   ├── exec.py          # run / exec
│       │   ├── tasks.py         # ps / logs / kill
│       │   ├── files.py         # ls / cat / fetch / rm
│       │   ├── envs.py          # env / pip
│       │   ├── devices.py       # device / config
│       │   └── sync.py          # sync
│       ├── api.py         # 兼容层：旧 Client 名 → Transport
│       ├── sync.py        # 兼容层：旧 scan 接口
│       └── cli.py         # 只做参数解析 + 分发，无业务逻辑
├── deploy/
│   └── deva.ipynb         # Colab 一键部署 notebook (cf tun + run deva)
└── deva-server/
    ├── server.py          # 启动器：读配置 → build_app → uvicorn
    └── deva_server/
        ├── app.py         # 组装：中间件 / 异常处理 / 挂路由
        ├── responses.py   # 统一响应壳 + 业务异常 → HTTP 码
        ├── routes/        # HTTP 端点，只做校验与转发
        │   ├── tasks.py   # /health /run /exec /tasks* /gpu
        │   ├── envs.py    # /env/*
        │   ├── sync.py    # /sync/*
        │   └── files.py   # /ls /cat /download /rm
        ├── services/      # 业务逻辑，不 import fastapi
        │   ├── tasks.py   # 提交 / 流式 / 回收 / 取消
        │   ├── envs.py    # venv 创建 / 列举 / pip
        │   ├── sync.py    # manifest 差集 / 落盘 / 删除
        │   ├── chunks.py  # 分片上传状态机
        │   ├── files.py   # ls / cat / tar / rm
        │   ├── gpu.py     # nvidia-smi 解析
        │   └── sse.py     # SSE 编码
        └── infra/         # 基础设施，不认识业务
            ├── settings.py      # 配置 → 不可变 Settings
            ├── paths.py         # 路径越界校验
            ├── security.py      # Bearer 鉴权依赖工厂
            ├── taskdb.py        # SQLite 任务表
            ├── procs.py         # 进程注册表
            ├── platform_info.py # OS 差异集中处
            └── logging_setup.py
```

依赖方向单向：`routes → services → infra`。infra 与 services 都不 import fastapi
路由层，故可脱离 HTTP 直接单测。

## 快速开始

### 服务端

```bash
pip install fastapi uvicorn pydantic python-multipart
# Ubuntu 24.04 等 PEP 668 环境: pip install --break-system-packages ...

cp deva-server/config.json.example deva-server/config.json   # 改 token
python deva-server/server.py                                  # 默认 0.0.0.0:8766
python deva-server/server.py --host 127.0.0.1 --port 9000     # 临时覆盖
python deva-server/server.py --reload                         # 开发模式
```

> 服务端包需要与 `server.py` 同级（`deva-server/deva_server/`）。启动器会自己把
> `server.py` 所在目录加进 `sys.path`，所以从任意目录调用都可以。

### 客户端

```bash
cd deva-client && pip install -e .
deva device add colab --url https://xxx.trycloudflare.com --token TOKEN --use
deva status
```

## 多设备

一个 CLI 管 N 台机器，注册表存在 `~/.deva/config.json`：

```json
{
  "active": "colab",
  "devices": {
    "colab": {"url": "https://a.trycloudflare.com", "token": "t1", "workspace": "bee", "sync_jobs": 8},
    "win":   {"url": "https://b.example.com",        "token": "t2", "workspace": "default"}
  }
}
```

设备选择优先级：

```
-d/--device NAME  >  项目 .deva/deva.toml  >  全局 active  >  唯一设备
```

`-d` 可写在子命令前后任意位置。`run`/`exec` 里 `--` 之后属于远端脚本，
此前的 `-d` 才归 deva：

```bash
deva device add gpu1 --url https://... --token ... --workspace train --jobs 12
deva device ls
deva device use gpu1
deva device check                 # 逐个探活，一台不通不影响其它

deva -d colab status              # 写法一
deva status -d colab              # 写法二
deva run train.py -d gpu1 -- --epochs 5     # -d 归 deva, -- 之后给脚本
deva run train.py -- --seed 7 -d whatever   # -d 归脚本, 不解析
```

项目钉死设备（进目录即生效，不用每次敲 -d）：

```bash
mkdir -p .deva && echo 'device = "gpu1"' > .deva/deva.toml
```

单设备字段修改：

```bash
deva config set workspace myjob
deva config set sync_jobs 16
deva config set active colab
deva config show
```

> 老版扁平配置（顶层直接 `url`/`token`/...）读取时自动包成 `devices["default"]`，
> 不写盘、不丢字段。第一次 `device add`/`use` 时才落成新结构。

## 并行同步

`deva sync` 是单向镜像（本地 → 远端），按 mtime+size 增量，**并行**传输：

```bash
deva sync                          # 用设备配置的 local_root
deva sync --root . --ws myjob
deva sync -j 16                    # 并发线程数
```

大文件自动分片（默认 >8MiB 走分片，块 4MiB）：

```bash
deva sync --chunk-threshold 8388608 --chunk-size 4194304
deva sync --retries 5              # 单块/单文件失败重试次数（默认 3，指数退避）
```

分片解决的问题：

| 场景 | 整文件单请求 | 分片并行 |
|---|---|---|
| 连接中途断 | 整个文件重传 | 只补缺块，可跨次续传 |
| GB 级文件 | 远端内存 / 反代体积限制 | 4MiB 流式落盘，无峰值内存 |
| 单块失败 | 整文件失败 | 该块退避重传，其它块照传 |
| 吞吐 | 单连接 | N 块并行 |

分片协议（客户端 `chunked.py` ↔ 服务端 `services/chunks.py`）：

```
POST   /sync/begin   登记，返回 upload_id + 已收/缺失块（断点续传）
POST   /sync/part    上传一块（幂等，重传覆盖）
GET    /sync/parts   查缺块
POST   /sync/finish  拼块落盘 → 更新 manifest
DELETE /sync/parts   放弃，清临时块
```

`upload_id` 由 `workspace|path|size|chunk_size|mtime` 的 SHA256 前 24 位决定，
所以重跑同一个 sync 天然续传；改了文件内容则 mtime 变，自动换新 upload_id。
分块临时文件放在 `work_root` 同级的 `.upload_tmp/`，拼合成功后自动删除。

服务端为什么必须配合：原 `/sync/file` 是「读 manifest → 改 → 写回」，并发上传会
互相覆盖导致 manifest 丢记录（下次又全量重传）。现在按 workspace 分锁 + 原子写
（临时文件 + `os.replace`），并发安全。

## 命令

| 命令 | 说明 |
|---|---|
| `deva status` / `deva gpu` | 连通性 + 服务端版本 / GPU 状态 |
| `deva run <script> [-- args]` | 异步提交脚本 |
| `deva exec "<cmd>"` | 前台执行 shell（SSE 流式） |
| `deva ps [-a]` | 列任务 |
| `deva logs <id> [-f] [-n N]` | 查日志，`-f` 跟随 |
| `deva kill <id>` | 杀进程组/树 |
| `deva sync` | 单向镜像同步（并行 + 分片） |
| `deva ls` / `cat` / `fetch` / `rm` | 远端文件操作 |
| `deva env ls\|create\|run` | venv 环境 |
| `deva pip <env> install\|uninstall\|show\|freeze` | pip 管理 |
| `deva device ls\|add\|rm\|use\|show\|check` | 多设备 |
| `deva config [show\|set\|path]` | 配置 |

## 安全提示

token 是唯一鉴权手段，用强随机值。公网暴露请套 Cloudflare Tunnel 或反代 + TLS，
不要 `0.0.0.0` + 弱 token。`deva exec` / `env run` 等于远端任意命令执行权限，
token 泄露即失控。
