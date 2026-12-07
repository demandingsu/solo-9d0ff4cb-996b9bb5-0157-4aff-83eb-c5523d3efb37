# 木偶戏换景暗场核查 + 巡演薄景片装箱试排接口（FastAPI + SQLite + Docker Compose）

本服务包含两套相互配套的舞监工具：

1. **暗场核查**：舞监发口令单前，核查**是否存在一份合法排法会让某次换景露在灯下**；
   口令表按编号存入 SQLite，支持修订退回、旧单停发与「当前编号全排法暗场才放行领单」。
2. **装箱试排**：巡演薄景片从箱顶拿取，场工按换景顺序取还、避免临时翻箱。
   按已保存口令表的换景编号录入整场取还顺序，求解各箱**开场从顶到底的装法**，
   并标明每次换景取还该找哪只箱；已封好的箱子可锁定开场装法。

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

## 3. 装箱试排：业务规则与判定口径

巡演的薄景片从**箱顶**拿，场工希望按换景顺序取还、不临时翻箱。试排接口按已保存口令表
（SQLite 中的修订编号，默认当前编号）的**换景编号**录入整场取还顺序，求出能用的开场装法。

1. **规模**：1～12 片景片（每片填厚度与可用箱子），2～3 只箱（每只填可叠总厚度）。
2. **开场状态**：所有景片都在箱内，每只箱内叠放且有箱顶/箱底顺序；
   箱内景片厚度之和不得超过该箱可叠总厚度；每片只能装入它**可用**的箱子。
3. **取还规则**：
   - `fetch/取`：景片当前必须在箱内且位于**箱顶**，否则该次取片无法执行；
   - `return/还`：景片当前必须在箱外，只能**叠回原箱箱顶**——景片整场不换箱；
   - 同一片景片可多次取还；**散场时所有景片必须全数归箱**。
4. **封箱**：已封好的箱子可提交它**从顶到底**的清单，该清单即这只箱固定的开场装法
   （归属与顺序都锁定），清单外的景片不能再装入该箱；封入景片仍须满足可用箱与容量。
5. **输出**：
   - 各箱**开场从顶到底**的景片清单、已用/剩余可叠厚度、是否封箱；
   - 每次换景取还该找哪只箱（含换景名称与中文指示语）；
   - 可行结果在服务端再做一遍独立逐步模拟复核（`verified_by_simulation=true`）。
6. **矛盾与无解原因**（响应 `reason` 码）：
   - `unknown_scene`：取还记录引用了口令表中不存在的换景编号；
   - `record_conflict`：取还记录自相矛盾——取箱外景片、还箱内片或散场未归箱；
   - `capacity_exceeded`：可用箱与可叠总厚度限制下不存在可行归属（附单片/分组超容说明）；
   - `order_conflict`：归属与容量都满足，但开场叠放次序无法满足全部箱顶取片要求，
     典型即**还片挡住下次取片**（结构化冲突 `return_blocks_next_fetch` 定位到具体步数、
     取片与挡片景片）；封箱清单顺序与取片矛盾也归此类。

## 4. 装箱试排：求解算法

取还顺序是固定的，装法的自由度只有两个：**归属**（每片未封箱景片选一只可用箱）与
**箱内开场顺序**。求解分三步（实现见 `app/packing_solver.py`）：

1. **记录矛盾检查**：只模拟“在箱/在外”状态，与装法无关地抓出取箱外片、还箱内片、散场未归箱。
2. **归属枚举**：未封箱景片按可用箱做带回溯的深度优先枚举，封箱景片归属已定；
   用容量上限与“封箱箱不接收清单外景片”剪枝，并对完整归属签名记忆化。
   规模至多 12 片 × 3 箱，实测 12 片满竞争场景 1ms 内返回。
3. **顺序推导与拓扑排序**：对每份归属，按取还序列推导每个箱内的开场先后约束
   （取片时仍在箱内的景片之间，谁必须在谁上面）。若历史还片动作已把挡片压在待取景片上面，
   直接产生不可解硬冲突；否则对约束图做确定性拓扑排序，得到一份合法的开场从顶到底清单。
   封箱箱则校验封箱清单是否满足全部约束（不满足即 `order_conflict`）。

## 5. 目录结构

```
/workspace
├── app/
│   ├── main.py               # FastAPI 路由：核查 / 修订 / 领单 / 装箱试排 / 查询 / 首页
│   ├── schemas.py            # 口令表 Pydantic 入站模型（中英别名）与规范化、结构校验
│   ├── solver.py             # 差分约束 BF 求解、正环提取、露景分支分析
│   ├── packing_schemas.py    # 装箱试排入站模型（中英别名）与规范化、结构校验
│   ├── packing_solver.py     # 取还矛盾检查、归属回溯枚举、开场顺序拓扑求解
│   ├── packing_demo_data.py  # 装箱可行/挡片/封箱/容量不足四份内置载荷
│   ├── db.py                 # SQLite 连接、建表、DB_PATH
│   ├── repository.py         # 修订/口令/约束/换景/领单日志的持久化
│   ├── seed.py               # 首次启动写入演示 1 号表
│   └── demo_data.py          # 口令表风险 / 安全修订 / 无解修订 三份内置载荷
├── examples/                 # 可直接 curl 的 JSON（口令表 3 份 + 装箱 4 份）
│   ├── sheet_risks.json          # 1 号表：SC1 有合法露景排法，SC2 已锁暗场
│   ├── sheet_safe.json           # 2 号修订：收紧 SC1 窗口，全部排法暗场
│   ├── sheet_infeasible.json     # 无解修订（最早 100 > 最晚 10）
│   ├── packing_feasible.json     # 装箱可行：6 片 / 3 箱整场取还
│   ├── packing_blocked.json      # 还片挡住下次取片（order_conflict）
│   ├── packing_sealed.json       # 一只箱已封箱，保留封箱开场装法
│   └── packing_capacity.json     # 容量装不下（capacity_exceeded）
├── tests/test_solver.py      # 口令表求解器 36 项断言（无第三方依赖）
├── tests/test_packing.py     # 装箱试排求解器 63 项断言（无第三方依赖）
├── scripts/smoke_flow.py      # 面向运行中服务的 95 项端到端冒烟（httpx）
├── test-results/             # 本次实测日志
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── requirements-dev.txt
└── README.md
```

## 6. 数据模型（SQLite）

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

## 7. API 一览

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
| POST | `/api/packing/rehearse`（别名 `/api/packing`） | **装箱试排**：按整场取还顺序求各箱开场从顶到底装法，标明每次取还找哪只箱；不可行时给出原因码与定位 |
| GET | `/api/packing/examples/{feasible\|blocked\|sealed\|capacity}` | 装箱试排内置示例载荷 |
| GET | `/api/packing/rules` | 装箱取还/封箱/容量判定口径与原因码说明 |
| GET | `/api/health` | 健康检查、DB 路径、当前编号与领单状态 |

口令表请求体示例（字段同时接受 `earliest/最早`、`before/先口令` 等别名，详见 /docs schema）：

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

装箱试排请求体示例（字段同样接受 `景片/厚度/可用箱子/箱子/可叠总厚度/封箱/取还顺序/动作`
等中文别名，动作支持 `fetch/取`、`return/还`）：

```json
{
  "revision_number": 1,
  "flats": [
    {"code": "P1", "thickness": 3, "allowed_boxes": ["B1", "B2"]},
    {"code": "P2", "thickness": 5, "allowed_boxes": ["B1"]}
  ],
  "boxes": [
    {"code": "B1", "capacity": 12},
    {"code": "B2", "capacity": 10}
  ],
  "sealed_boxes": [
    {"box": "B1", "sealed_flats": ["P3", "P1", "P2"]}
  ],
  "operations": [
    {"scene": "SC1", "action": "fetch", "flat": "P1"},
    {"scene": "SC1", "action": "return", "flat": "P1"}
  ]
}
```

## 8. 启动方式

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

## 9. /docs 演示脚本（与 `examples/` 对应）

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

# 7) 装箱试排（可行）-> 各箱开场从顶到底清单 + 每次取还找哪只箱
curl -s -X POST $B/api/packing/rehearse -H 'Content-Type: application/json' \
  --data-binary @examples/packing_feasible.json | python3 -m json.tool

# 8) 装箱试排（还片挡住下次取片）-> feasible=false, reason=order_conflict
curl -s -X POST $B/api/packing/rehearse -H 'Content-Type: application/json' \
  --data-binary @examples/packing_blocked.json

# 9) 封箱试排：B1 按封箱清单 [P3,P1,P2] 保留开场装法
curl -s -X POST $B/api/packing/rehearse -H 'Content-Type: application/json' \
  --data-binary @examples/packing_sealed.json

# 10) 容量不足 -> feasible=false, reason=capacity_exceeded
curl -s -X POST $B/api/packing/rehearse -H 'Content-Type: application/json' \
  --data-binary @examples/packing_capacity.json

# 11) 装箱规则口径与内置示例
curl -s $B/api/packing/rules
curl -s $B/api/packing/examples/blocked
```

## 10. 实测结果（2026-12-07，本环境真实执行）

### 10.1 口令表求解器/判定口径断言

命令：`.venv/bin/python tests/test_solver.py` → 退出码 0，
**36 项断言全部通过**（日志 `test-results/solver-tests.log`）。覆盖：

- 基础窗口+间隔可行解、解通过独立复核；
- `earliest>latest` 与间隔矛盾均判无解并给出正环；
- 演示 1 号表：基础可行，**仅 SC1 露景**、SC2 被窗口锁死为暗场；
  见证排法含全部 11 条口令时刻、满足全部合法约束且确实 `S1=60 < LO1=80`；
- 安全修订 2 号：两个换景的四个违规分支全部不可行，`all_dark=true`，并求出暗场参考排法；
- 同秒对齐 `S==LO`、`F==ON` 正确判为暗场；分支 B（收工晚于亮灯）可检出；
- 中文键/别名与 `strict=true` 规范化正确。

### 10.2 装箱试排求解器断言（含“归还挡住下次取片”和“封箱后试排”）

命令：`.venv/bin/python tests/test_packing.py` → 退出码 0，
**63 项断言全部通过**（日志 `test-results/packing-tests.log`）。覆盖：

- 可行示例：3 只箱开场清单覆盖全部 6 片且不重不漏、归属都在可用箱内、厚度不超容量、
  每次取还都标明箱子，并通过独立逐步模拟；
- **归还挡住下次取片**：`packing_blocked` 判 `order_conflict`，
  结构化冲突 `return_blocks_next_fetch` 同时定位第 3 步（P1 挡 P2）与第 5 步（P2 挡 P1）；
- **封箱后试排**：`packing_sealed` 可行且 B1 开场清单严格等于封箱清单 `[P3,P1,P2]`、
  `sealed=true`、清单外景片全部落在 B2/B3、封箱景片归属锁定；
  另测封箱顺序与取片矛盾时正确判 `order_conflict`；
- 容量不足判 `capacity_exceeded` 并给出“同可用箱集合合计厚度超容”的可读说明；
- 取还记录矛盾三类：取箱外景片 `fetch_while_outside`、还箱内片 `return_while_inside`、
  散场未归箱 `not_all_returned`；未知换景编号判 `unknown_scene`；
- 连续取两片时开场上下顺序正确、同片多次取还可行、从不取还的惰性片也必须在开场箱内；
- 结构校验（景片重号、引用不存在的箱、封箱清单重复、封入非可用箱）与中文别名/中文动作；
- 12 片 × 3 箱满竞争规模 **0.3ms** 返回并通过模拟；贴边容量（用满不超限）可行。

### 10.3 端到端 HTTP 冒烟

命令：`.venv/bin/python scripts/smoke_flow.py`（对真实 uvicorn 服务，全新空库启动）
→ 退出码 0，**95 项检查全部通过，0 失败**（完整日志 `test-results/smoke-flow.log`，
原口令表流程 51 项 + 装箱试排 44 项）。口令表部分关键实测输出：

- `GET /docs` 200 且引用 Swagger UI；`/openapi.json` 含全部路径与 SheetIn/PackingPlanIn 示例；
  `/redoc` 200；接口按 `核查 / 口令表修订 / 领单 / 装箱试排 / 系统` 分组。
- `GET /api/verify/current` 读库核查与 `/api/revisions/current` 的 `claim_gate` 均正确：
  1 号表 `claimable=false` 并给出原因（存在 SC1 露景），安全修订 2 号 `claimable=true`。
- 启动自动种子：`GET /api/health` → `current_number=1, current_claim_state=open, version=1.1.0`，
  本次实测 DB 落在临时路径 `/tmp/cue-smoke2/cue_sheets.db`（由 `DB_PATH` 指定）。
- `POST /api/verify`（sheet_risks.json）→ `solvable=true, exposure_count=1`，
  露景换景 `SC1`，违规 `start_before_lights_out`，见证排法含全部 11 条口令时刻。
- `POST /api/claim {"number":1}` → **409 `scene_exposed`**，响应带完整报告；
  随后 `GET /api/revisions/1` 仍为 `open`。
- 提交 `sheet_infeasible.json` → **409 `revision_infeasible`** 且含正环冲突；
  `GET /api/revisions` 编号列表仍只有 `[1]`，当前与领单状态不变。
- 提交 `sheet_safe.json` → **201**，新编号 `2` 且 `is_current=true`，
  报告 `all_dark=true, exposure_count=0`；1 号 `is_current=false`。
- `POST /api/claim {"number":2,"claimant":"舞监·小李"}` → **200 领单成功**；
  再领 1 号 → **410 `old_sheet_stopped`**；重复领 2 号 → 200 幂等。
- 2 号已领状态下再次提交无解修订 → 仍 409 退回；当前仍为 2 号、
  `claim_state=claimed`、领单人仍为「舞监·小李」——**原表与领单状态沿用**。
- 领不存在的 999 号 → 404；`GET /api/claim-log` 含
  `blocked_exposed / issued / stale_number / already_claimed / not_found` 五类记录。

装箱试排部分（对同一服务真实 HTTP 调用）关键实测输出：

- `POST /api/packing/rehearse`（packing_feasible.json）→ **`feasible=true`**，
  输出开场清单 `B1=[P1,P2,P3]（厚10/12）`、`B2=[P4,P6]（厚10/10）`、`B3=[P5]（厚4/12）`，
  归属 `P1→B1 … P6→B2`，6 条取还指示全部带换景名称与中文指令，
  `verified_by_simulation=true`；冒烟脚本用**独立箱顶模拟**再复核一遍，0 问题。
- `POST /api/packing`（别名路径）与正式路径结果等价。
- **实测归还挡住下次取片**（packing_blocked.json）→ `feasible=false, reason=order_conflict`，
  `hard_conflicts` 给出两条 `return_blocks_next_fetch`：
  第 3 步取 P2 被第 2 步还回的 P1 挡住、第 5 步取 P1 被第 4 步还回的 P2 挡住，
  并明示“任何开场装法都无法执行该取片”。
- **实测封箱后的试排**（packing_sealed.json）→ `feasible=true`，
  B1 `sealed=true` 且 `opening_stack_top_to_bottom == ["P3","P1","P2"]` 与封箱清单逐项一致，
  独立模拟通过；把封箱清单改成与取片矛盾的 `[P1,P3,P2]` 后 → `order_conflict`。
- 容量不足（packing_capacity.json）→ `feasible=false, reason=capacity_exceeded`，
  详情“只能装入 ['B1'] 的景片合计厚度 16，超过这些箱子的剩余可叠厚度之和 10”。
- 取箱外景片/散场未归箱 → `record_conflict`；未知换景 `SC999` → `unknown_scene`；
  引用不存在的箱子、只提交 1 只箱 → **422** `invalid_packing_plan`；
  口令表编号 999 不存在 → **404** `revision_not_found`。
- `GET /api/packing/examples/{feasible,blocked,sealed,capacity}` 均 200，未知示例 404；
  中文别名+中文动作（取/还）载荷试排 `feasible=true`；`GET /api/packing/rules` 返回完整口径。

### 10.4 SQLite 落库核对（直接查询）

- 表：`revision / cue / cue_constraint / scene_change / claim_log`（+ sqlite_sequence）。
- 两轮修订各有 11 条 `cue`、3 条 `cue_constraint`、2 条 `scene_change`；
  修订 1 `is_current=0/claim_state=open`，修订 2 `is_current=1/claim_state=claimed`。
- `revision.check_json` 中 1 号快照为 `solvable=true, all_dark=false, exposure_count=1, [SC1]`。
- `claim_log` 完整记录上述领单/拒领序列。
- 装箱试排为**无状态试算**：不写库、不改变口令表与领单状态，仅依据已保存口令表的换景编号做校验。

### 10.5 持久化与容器环境契约

- 停止 uvicorn 后用同一数据库重启：`/api/health` 仍报原当前编号与领单状态，
  领单日志仍在——SQLite 持久化与状态沿用成立。
- 本次以 `DB_PATH=/tmp/cue-smoke2/cue_sheets.db` 按 Compose 的环境契约启动
  （命令与 Dockerfile `CMD` 完全相同：`uvicorn app.main:app --host 0.0.0.0 --port 8000`）：
  数据库在该路径自动创建、仅种子 1 号，口令表与装箱两套接口均正常。
- `docker-compose.yml` 通过 PyYAML 解析（服务 `cue-dark-check`，端口 `8000:8000`，
  `DB_PATH=/data/cue_sheets.db`，卷 `cue-data:/data`）；`Dockerfile` 为 `COPY app ./app`
  整体拷贝，新增模块随镜像生效，关键指令齐备；
  全部 Python 文件 `compileall` 通过；运行日志无 traceback。

复现测试：

```bash
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/python tests/test_solver.py
.venv/bin/python tests/test_packing.py
DB_PATH=/tmp/cue-smoke/cue_sheets.db \
  .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 &
.venv/bin/python scripts/smoke_flow.py
```

## 11. 待补之处 / 已知限制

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
9. **装箱试排为无状态试算**：当前不保存试排方案、不与口令表修订绑定版本；
   厚度模型为一维可叠总厚度（未建模异形片、箱内隔断、重量与取还人力/工时）；
   归属枚举面向 12 片 × 3 箱的指定规模，若放宽规模或增加约束需换 CP/ILP 求解。
10. **封箱语义锁定现状**：封箱清单必须自洽（容量、可用箱、不重片），
    不支持“部分封箱/留口”或演出中途解封；如需多日巡演各场站次差异，需要再加场次维度。
