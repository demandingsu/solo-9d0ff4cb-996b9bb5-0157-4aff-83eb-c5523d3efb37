# 木偶戏换景暗场核查接口（FastAPI + SQLite + Docker Compose）

舞监发口令单前，用本服务核查：**是否存在一份合法排法会让某次换景露在灯下**；
口令表按编号存入 SQLite，支持修订退回、旧单停发与「当前编号全排法暗场才放行领单」。

- 交互文档：启动后打开 <http://localhost:8000/docs>（Swagger UI，已内置示例，可直接 Try it out）
- 只读文档：<http://localhost:8000/redoc>
- 首页导航与 curl 演示：<http://localhost:8000/>

---

## 1. 业务规则与判定口径

所有时刻都是**整数秒**（相对演出时间轴）。

1. 每条口令 `cue` 填写允许的最早/最晚整数秒：`earliest <= t_cue <= latest`。
2. 可指定两条口令的先后与最小间隔：`t[after] - t[before] >= min_interval`
   （`min_interval=0` 允许同秒；要求严格先后可填 `>=1` 或 `"strict": true`）。
3. 每次换景指定四条口令：开工 `start`、收工 `finish`、熄灯 `lights_out`、亮灯 `lights_on`：
   - 开工严格早于收工：`t[start] < t[finish]`（整数秒 ⇔ 差值 ≥ 1）；
   - 熄灯严格早于亮灯：`t[lights_out] < t[lights_on]`（差值 ≥ 1）。
4. 暗场包含边界（题目明确允许同秒对齐）：
   - 同秒熄灯可开工：安全条件 `t[start] >= t[lights_out]`；
   - 同秒收工可亮灯：安全条件 `t[finish] <= t[lights_on]`。
5. **露景存在性**：在全部合法约束下，只要以下任一违规分支仍有解，就存在会露景的合法排法：
   - 开工早于熄灯：`t[start] < t[lights_out]` ⇔ 加约束 `t[lights_out] - t[start] >= 1`；
   - 收工晚于亮灯：`t[finish] > t[lights_on]` ⇔ 加约束 `t[finish] - t[lights_on] >= 1`。
   核查响应会指出是**哪次换景**、违规类型，并给出该份排法中**每一条口令**的整数秒时刻。
6. **领单闸门**：凭当前编号领单时，对每次换景的两个违规分支都必须**不可行**
   （即所有合法排法都让换景留在暗场），否则返回 `409 scene_exposed` 与露景报告，不改变领单状态。
7. **修订策略**：
   - 修订先做基础可行性核查；**无解（约束矛盾）的修订直接 `409` 退回、不写库**，
     当前口令表与领单状态原样沿用；
   - 可行修订落库为新的自增**编号**并成为唯一当前编号，旧编号立即 `is_current=0`；
   - 此后凭旧编号领单返回 `410 old_sheet_stopped`（旧单停发）；旧编号仍可只读查询。
   - 领单成功后该编号 `claim_state=claimed`（记录领单人、时间）；重复领取幂等；
     所有领单/拒领尝试写入 `claim_log` 审计表。

## 2. 求解算法

全部约束都是差分约束 `t[v] >= t[u] + w`，建成带权有向图（边 `u -> v` 权 `w`）：

- 时间窗借锚点节点 `Z`（0 秒基准）：`Z -> i` 权 `earliest`、`i -> Z` 权 `-latest`；
- 间隔/次序约束按上式加边；场景两条严格次序加权 `1` 的边。

用**最长路 Bellman-Ford**（所有节点距离初值 0，等价虚拟源连权 0 边）：

- 第 `n` 轮仍可松弛 ⇒ 存在**正环** ⇒ 无合法排法，并回溯给出矛盾环；
- 收敛后距离即一组整数解，整体减去锚点距离令 `t_Z=0`，再用独立复核函数逐条校验窗口/约束/次序。

露景判定即对每个换景分别在基础图上追加一条违规边后重解；另外求一组满足全部暗场包含的
`dark_schedule` 供修订参考。规模为口令数级别的小图，毫秒级完成，无外部求解器依赖。

## 3. 目录结构

```
/workspace
├── app/
│   ├── main.py          # FastAPI 路由：核查 / 修订 / 领单 / 查询 / 首页
│   ├── schemas.py       # Pydantic 入站模型（兼容中英文字段别名）与规范化、结构校验
│   ├── solver.py        # 差分约束 BF 求解、正环提取、露景分支分析
│   ├── db.py            # SQLite 连接、建表、DB_PATH
│   ├── repository.py    # 修订/口令/约束/换景/领单日志的持久化
│   ├── seed.py          # 首次启动写入演示 1 号表
│   └── demo_data.py     # 风险表 / 安全修订 / 无解修订 三份内置载荷
├── examples/            # 可直接 curl 的三份 JSON（与内置演示数据一致）
│   ├── sheet_risks.json       # 1 号表：SC1 有合法露景排法，SC2 已锁暗场
│   ├── sheet_safe.json        # 2 号修订：收紧 SC1 窗口，全部排法暗场
│   └── sheet_infeasible.json  # 无解修订（最早 100 > 最晚 10）
├── tests/test_solver.py      # 求解器/判定口径 36 项断言（无第三方依赖）
├── scripts/smoke_flow.py      # 面向运行中服务的 51 项端到端冒烟（httpx）
├── test-results/             # 本次实测日志（solver-tests.log / smoke-flow.log）
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── requirements-dev.txt
└── README.md
```

## 4. 数据模型（SQLite）

- `revision`：编号 `number`(唯一自增)、标题、`is_current`（至多一个当前）、
  `claim_state`(`open/claimed`)、`claimant`、`claimed_at`、`created_at`、
  `payload_json`（规范化口令表完整快照，核查以它为准）、`check_json`（提交时报告快照）。
- `cue`：修订下的口令 `code/name/earliest/latest/position`，`UNIQUE(revision_id, code)`。
- `cue_constraint`：`before_code/after_code/min_interval/position`。
- `scene_change`：`code/name/start_code/finish_code/lights_out_code/lights_on_code/position`。
- `claim_log`：每次领单尝试 `revision_number/claimant/result/detail_json/created_at`，
  `result ∈ issued / already_claimed / blocked_exposed / blocked_infeasible / stale_number / not_found`。

数据库路径由环境变量 `DB_PATH` 决定，默认 `./data/cue_sheets.db`；
Docker Compose 中为 `/data/cue_sheets.db` 并挂载命名卷 `cue-data`。
首次启动自动建表并写入演示 1 号表（已验证的风险场景）。

## 5. API 一览

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/verify`（别名 `/verify`） | 核查任意口令表（不落库），返回可行性、每个换景的露景判定与见证排法 |
| GET/POST | `/api/verify/current` | 核查 SQLite 中当前生效编号的口令表，响应含实时报告与 `claim_gate` 领单闸门状态 |
| POST | `/api/revisions` | 提交修订；无解 → 409 退回不写库；可行 → 201 生成新当前编号并附核查报告 |
| GET | `/api/revisions` | 全部编号摘要（当前标记、领单状态、各类条数） |
| GET | `/api/revisions/current`（别名 `/api/current`、`/api/sheets/current`） | 当前编号完整表 + 实时核查报告 + `claim_gate`（`claimable/reason/exposure_count`） |
| GET | `/api/revisions/{n}`（别名 `/api/sheets/{n}`） | 按编号查完整表、实时报告与领单闸门 |
| POST | `/api/claim` |  body `{"number": n, "claimant": "…"}` 凭编号领单 |
| POST | `/api/revisions/{n}/claim`、`/api/sheets/{n}/claim` | 路径式领单（body 可只给 `claimant`） |
| GET | `/api/claim-log` | 领单/拒领审计 |
| GET | `/api/rules` | 判定语义说明 |
| GET | `/api/examples/{risk|safe|infeasible}` | 内置示例载荷 |
| GET | `/api/health` | 健康检查、DB 路径、当前编号与领单状态 |

请求体示例（字段同时接受 `earliest/最早`、`before/先口令` 等别名，详见 /docs schema）：

```json
{
  "title": "木偶戏口令表",
  "cues": [
    {"code": "S1", "name": "换景一·开工", "earliest": 60, "latest": 90},
    {"code": "LO1", "name": "换景一·熄灯", "earliest": 80, "latest": 100},
    {"code": "LF1", "name": "换景一·收工", "earliest": 100, "latest": 130},
    {"code": "ON1", "name": "换景一·亮灯", "earliest": 120, "latest": 140}
  ],
  "constraints": [
    {"before": "PUPPET", "after": "S1", "min_interval": 30}
  ],
  "scene_changes": [
    {"code": "SC1", "name": "换景一", "start": "S1", "finish": "LF1",
     "lights_out": "LO1", "lights_on": "ON1"}
  ]
}
```

## 6. 启动方式

### 6.1 Docker Compose（交付指定方式）

```bash
docker compose up --build
# 打开 http://localhost:8000/docs
```

- 镜像基于 `python:3.12-slim`，启动命令即容器内 `uvicorn app.main:app --host 0.0.0.0 --port 8000`；
- 内置 `HEALTHCHECK` 打 `/api/health`；SQLite 存于命名卷 `cue-data:/data`；
- 首次启动自动建表、写入 1 号演示表。停止：`docker compose down`（加 `-v` 会删数据卷）。

### 6.2 本地虚拟环境（本仓库实测方式）

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
# 打开 http://localhost:8000/docs
```

> 本构建沙箱是 Debian 12、非 root、**没有 docker/podman 等容器运行时**（无 docker CLI、
> 无 `/var/run/docker.sock`），因此无法在此实际执行 `docker compose up`。
> 已用与 Dockerfile `CMD` 完全相同的 uvicorn 命令启动并完成全部实测，
> 且用 `DB_PATH=/tmp/cue-docker-test/cue_sheets.db` 按 Compose 的环境契约另起实例验证过；
> `docker-compose.yml` 与 `Dockerfile` 已做 YAML/指令校验。在有 Docker 的机器上按 6.1 即可复现。

## 7. /docs 演示脚本（与 `examples/` 对应）

```bash
B=http://localhost:8000
# 1) 核查 1 号风险表：报告 SC1 露景 + 一份 11 条口令时刻的见证排法
curl -s -X POST $B/api/verify -H 'Content-Type: application/json' \
  --data-binary @examples/sheet_risks.json | python3 -m json.tool

# 2) 凭当前编号 1 领单 -> 409 scene_exposed（不改变 open 状态）
curl -s -X POST $B/api/claim -H 'Content-Type: application/json' -d '{"number":1}'

# 3) 提交无解修订 -> 409 revision_infeasible，不产生新编号
curl -s -X POST $B/api/revisions -H 'Content-Type: application/json' \
  --data-binary @examples/sheet_infeasible.json

# 4) 提交安全修订 -> 201，生效为当前编号 2，all_dark=true
curl -s -X POST $B/api/revisions -H 'Content-Type: application/json' \
  --data-binary @examples/sheet_safe.json

# 5) 领 2 号单 -> 200 成功（附参考排法与回执）
curl -s -X POST $B/api/claim -H 'Content-Type: application/json' -d '{"number":2,"claimant":"舞监"}'

# 6) 再领旧编号 1 -> 410 old_sheet_stopped
curl -s -X POST $B/api/claim -H 'Content-Type: application/json' -d '{"number":1}'
```

## 8. 实测结果（2026-12-07，本环境真实执行）

### 8.1 求解器/判定口径断言

命令：`.venv/bin/python tests/test_solver.py` → 退出码 0，
**36 项断言全部通过**（日志 `test-results/solver-tests.log`）。覆盖：

- 基础窗口+间隔可行解、解通过独立复核；
- `earliest>latest` 与间隔矛盾均判无解并给出正环；
- 演示 1 号表：基础可行，**仅 SC1 露景**、SC2 被窗口锁死为暗场；
  见证排法含全部 11 条口令时刻、满足全部合法约束且确实 `S1=60 < LO1=80`；
- 安全修订 2 号：两个换景的四个违规分支全部不可行，`all_dark=true`，并求出暗场参考排法；
- 同秒对齐 `S==LO`、`F==ON` 正确判为暗场；分支 B（收工晚于亮灯）可检出；
- 中文键/别名与 `strict=true` 规范化正确。

### 8.2 端到端 HTTP 冒烟

命令：`.venv/bin/python scripts/smoke_flow.py`（对真实 uvicorn 服务）→ 退出码 0，
**51 项检查全部通过，0 失败**（完整日志 `test-results/smoke-flow.log`）。关键实测输出：

- `GET /docs` 200 且引用 Swagger UI；`/openapi.json` 含全部路径与 SheetIn 示例；`/redoc` 200。
- `GET /api/verify/current` 读库核查与 `/api/revisions/current` 的 `claim_gate` 均正确：
  1 号表 `claimable=false` 并给出原因（存在 SC1 露景），安全修订 2 号 `claimable=true`。
- 启动自动种子：`GET /api/health` → `current_number=1, current_claim_state=open`，
  DB 落在 `/workspace/data/cue_sheets.db`。
- `POST /api/verify`（sheet_risks.json）→ `solvable=true, exposure_count=1`，
  露景换景 `SC1`，违规 `start_before_lights_out`，见证排法：
  `{"OPEN":0,"PUPPET":20,"S1":60,"LO1":80,"LF1":100,"ON1":120,"S2":196,"LO2":180,
    "LF2":215,"ON2":221,"EXIT":300}`（11 条全覆盖，冒烟脚本独立复核全部合法）。
- `POST /api/claim {"number":1}` → **409 `scene_exposed`**，响应带完整报告；
  随后 `GET /api/revisions/1` 仍为 `open`。
- 提交 `sheet_infeasible.json` → **409 `revision_infeasible`** 且含正环冲突；
  `GET /api/revisions` 编号列表仍只有 `[1]`，当前与领单状态不变。
- 提交 `sheet_safe.json` → **201**，新编号 `2` 且 `is_current=true`，
  报告 `all_dark=true, exposure_count=0`；1 号 `is_current=false`。
- `POST /api/claim {"number":2,"claimant":"舞监·小李"}` → **200 领单成功**，
  回执 `number=2 / claimant=舞监·小李 / claim_state=claimed`；库中 2 号变为 `claimed`。
- 再领 1 号 → **410 `old_sheet_stopped`**，响应 `current_number=2`。
- `POST /api/revisions/2/claim`（路径别名）→ 200 `already_claimed=true`（幂等）。
- 2 号已领状态下再次提交无解修订 → 仍 409 退回；当前仍为 2 号、
  `claim_state=claimed`、领单人仍为「舞监·小李」——**原表与领单状态沿用**。
- 领不存在的 999 号 → 404；`GET /api/claim-log` 含
  `blocked_exposed / issued / stale_number / already_claimed / not_found` 五类记录。
- 原生 `curl --data-binary @examples/sheet_risks.json` 复核与文档命令一致；
  中文别名载荷核查返回 `all_dark=true`。

### 8.3 SQLite 落库核对（直接查询）

- 表：`revision / cue / cue_constraint / scene_change / claim_log`（+ sqlite_sequence）。
- 两轮修订各有 11 条 `cue`、3 条 `cue_constraint`、2 条 `scene_change`；
  修订 1 `is_current=0/claim_state=open`，修订 2 `is_current=1/claim_state=claimed`。
- `revision.check_json` 中 1 号快照为 `solvable=true, all_dark=false, exposure_count=1, [SC1]`。
- `claim_log` 完整记录上述领单/拒领序列。

### 8.4 持久化与容器环境契约

- 停止 uvicorn 后用同一 `data/cue_sheets.db` 重启：`/api/health` 仍报
  `current_number=2, current_claim_state=claimed`，领单日志 5 条仍在，
  再领 2 号返回幂等回执——SQLite 持久化与状态沿用成立。
- 另以 `DB_PATH=/tmp/cue-docker-test/cue_sheets.db` 在 8001 端口按容器同款方式启动：
  数据库在该路径自动创建、仅种子 1 号、核查报 SC1、领 1 号 409，环境变量契约正确。
- `docker-compose.yml` 通过 PyYAML 解析（服务 `cue-dark-check`，端口 `8000:8000`，
  `DB_PATH=/data/cue_sheets.db`，卷 `cue-data:/data`）；`Dockerfile` 关键指令齐备；
  全部 Python 文件 `compileall` 通过；运行日志无 traceback。

复现测试：

```bash
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/python tests/test_solver.py
.venv/bin/uvicorn app.main:app --port 8000 &
.venv/bin/python scripts/smoke_flow.py
```

## 9. 待补之处 / 已知限制

1. **未在本沙箱实跑 Docker**：环境无容器运行时且非 root，`docker compose up --build`
   仅完成文件校验与等价 uvicorn/DB_PATH 实测；建议在 Docker 主机首次执行时确认
   镜像构建、命名卷与 healthcheck（预期与本地一致）。
2. **无鉴权与角色权限**：当前接口开放，适合本地演示/内网核查；正式发单需加
   登录、舞监/修订人/审核人角色、操作鉴权与 HTTPS。
3. **修订流程是「提交即生效」**：没有草稿、审批、回滚到指定旧版本的接口；
   目前靠「无解退回 + 编号递增 + 旧单停发」保证安全，后续可加修订草稿/审批与版本对比。
4. **求解器面向差分约束小图**：口令规模在数百条内为毫秒级；若未来出现非线性/
   资源冲突（同一灯控台、人力占用），需引入 ILP/CP-SAT 或增量求解。
5. **时间轴为相对整数秒**：未映射真实时钟/跨日与排练节拍；若要对接演出时间表，
   需增加时间原点与日期字段。
6. **测试与工程化**：目前是独立断言脚本 + HTTP 冒烟（日志在 `test-results/`），
   尚未接 pytest/CI、覆盖率与容器内冒烟；可补 GitHub Actions 与 `pytest`。
7. **可观测/运维**：未加结构化日志、指标与 SQLite 备份/迁移机制（当前 schema 由
   `CREATE TABLE IF NOT EXISTS` 初始化，后续字段演进需要 migration）。
8. **演示前端**：`/` 为导航页，核心交互在 `/docs`；后续可做甘特图式排法可视化与
   露景高亮的专用页面（核查响应已含全部所需时刻数据）。
