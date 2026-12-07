"""FastAPI 应用：木偶戏换景暗场核查与口令表领单。

启动：
    uvicorn app.main:app --host 0.0.0.0 --port 8000
或：
    docker compose up --build
交互文档：http://localhost:8000/docs
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from . import repository
from .db import DB_PATH, init_db
from .demo_data import INFEASIBLE_PAYLOAD, RISK_PAYLOAD, SAFE_PAYLOAD
from .schemas import ClaimIn, SheetIn, SheetStructureError, normalize_sheet
from .seed import seed_demo_if_empty
from .solver import analyze

EXAMPLE_PAYLOADS = {
    "risk": RISK_PAYLOAD,
    "risks": RISK_PAYLOAD,
    "safe": SAFE_PAYLOAD,
    "fixed": SAFE_PAYLOAD,
    "infeasible": INFEASIBLE_PAYLOAD,
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    seeded = seed_demo_if_empty()
    app.state.seeded_demo = seeded
    yield


app = FastAPI(
    title="木偶戏换景暗场核查接口",
    version="1.0.0",
    description=(
        "舞监口令单核查服务：\n\n"
        "- 每条口令填写最早/最晚整数秒；可声明两条口令的先后与最小间隔。\n"
        "- 每次换景指定开工/收工/熄灯/亮灯四条口令，开工严格早于收工、熄灯严格早于亮灯；"
        "同秒熄灯可开工、同秒收工可亮灯。\n"
        "- 核查接口判断是否**存在合法排法**使某次换景露在灯下，并给出该排法中每条口令的时刻。\n"
        "- 修订无解则退回、沿用原表与领单状态；修订生效即成为当前编号并停发旧单。\n"
        "- 凭当前编号领单时，要求**所有合法排法**都让换景留在暗场内，否则拒领并返回露景排法。"
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def error_response(status_code: int, error: str, message: str, **extra: Any) -> JSONResponse:
    payload: dict[str, Any] = {"ok": False, "error": error, "message": message}
    payload.update(extra)
    return JSONResponse(status_code=status_code, content=payload)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={
            "ok": False,
            "error": "validation_error",
            "message": "请求体不符合口令表 schema，请查看 errors 与 /docs 中的示例。",
            "errors": exc.errors(),
        },
    )


def _parse_sheet_or_error(sheet_in: SheetIn):
    try:
        return normalize_sheet(sheet_in), None
    except SheetStructureError as exc:
        return None, error_response(
            422, "invalid_sheet", "口令表结构不合法，修订未被接收。", errors=exc.errors
        )


def _detail_from_row(row: dict[str, Any]) -> dict[str, Any]:
    sheet = repository.load_sheet(row)
    analysis = analyze(sheet)
    summary = {
        "number": row["number"],
        "title": row["title"],
        "is_current": bool(row["is_current"]),
        "claim_state": row["claim_state"],
        "claimant": row["claimant"],
        "claimed_at": row["claimed_at"],
        "created_at": row["created_at"],
        "cue_count": row.get("cue_count"),
        "constraint_count": row.get("constraint_count"),
        "scene_count": row.get("scene_count"),
    }
    if not row["is_current"]:
        gate_reason = "该编号已被新修订取代，旧单停发，不能领单（只读查询可用）。"
    elif not analysis.solvable:
        gate_reason = "该口令表无合法排法，不能领单。"
    elif analysis.exposures:
        gate_reason = (
            f"存在 {len(analysis.exposures)} 次换景的合法露景排法，"
            "不满足所有合法排法均暗场，不能领单；请按报告修订。"
        )
    else:
        gate_reason = "所有合法排法均让换景留在暗场内，可以领单。"
    claim_gate = {
        "number": row["number"],
        "is_current": bool(row["is_current"]),
        "claim_state": row["claim_state"],
        "claimable": bool(row["is_current"]) and analysis.solvable and not analysis.exposures,
        "exposure_count": len(analysis.exposures),
        "solvable": analysis.solvable,
        "reason": gate_reason,
    }
    return {
        "ok": True,
        "revision": summary,
        "claim_gate": claim_gate,
        "sheet": sheet.to_dict(),
        "report": analysis.to_report(),
        "stored_check_report": repository.load_check_report(row),
    }


# ---------------------------------------------------------------------------
# 系统
# ---------------------------------------------------------------------------

@app.get("/api/health", tags=["系统"], summary="健康检查与当前编号")
def health() -> dict[str, Any]:
    current = repository.get_current_row()
    return {
        "ok": True,
        "status": "ok",
        "db_path": DB_PATH,
        "current_number": current["number"] if current else None,
        "current_claim_state": current["claim_state"] if current else None,
        "app": "puppet-cue-dark-check",
        "version": app.version,
    }


@app.get("/api/rules", tags=["系统"], summary="核查语义说明")
def rules() -> dict[str, Any]:
    return {
        "time_unit": "integer_seconds",
        "cue_window": "earliest <= t_cue <= latest",
        "pair_constraint": "t[after] - t[before] >= min_interval（min_interval=0 允许同秒；strict=true 额外要求严格先后）",
        "scene_hard_order": [
            "t[start_work] < t[finish_work]（整数秒差 >= 1）",
            "t[lights_out] < t[lights_on]（整数秒差 >= 1）",
        ],
        "dark_containment": [
            "t[start_work] >= t[lights_out]（同秒熄灯可开工）",
            "t[finish_work] <= t[lights_on]（同秒收工可亮灯）",
        ],
        "exposure_exists": "存在合法排法满足 t[start] < t[lights_out] 或 t[finish] > t[lights_on]",
        "claim_gate": "当前编号下所有合法排法均不满足任何露景违规分支，方可领单",
        "revision_policy": "基础约束无解的修订退回且不写库；可行修订生效为新当前编号，旧编号立即停发",
    }


@app.get("/api/examples/{name}", tags=["系统"], summary="获取内置示例口令表")
def get_example(name: str) -> dict[str, Any]:
    payload = EXAMPLE_PAYLOADS.get(name.lower())
    if payload is None:
        return error_response(
            404, "example_not_found",
            f"示例 {name!r} 不存在，可选：risk / safe / infeasible",
        )
    return {"ok": True, "name": name.lower(), "sheet": payload}


# ---------------------------------------------------------------------------
# 核查接口（不落库）
# ---------------------------------------------------------------------------

@app.post("/api/verify", tags=["核查"], summary="核查一份口令表：是否存在露景合法排法")
@app.post("/verify", tags=["核查"], summary="核查（别名路径）")
def verify_sheet(sheet: SheetIn) -> dict[str, Any]:
    normalized, error = _parse_sheet_or_error(sheet)
    if error is not None:
        return error
    analysis = analyze(normalized)
    report = analysis.to_report()
    if not analysis.solvable:
        return {
            "ok": False,
            "solvable": False,
            "all_dark": False,
            "message": "该口令表无任何合法排法（约束矛盾）。",
            **report,
        }
    if analysis.exposures:
        names = "、".join(f"{s.code}({s.name or '未命名'})" for s in analysis.exposures)
        message = (
            f"发现 {len(analysis.exposures)} 次换景存在合法露景排法：{names}。"
            "exposures[].witness_schedule 列出该排法中每条口令的时刻。"
        )
    else:
        message = "所有合法排法均让全部换景留在暗场内，可凭当前编号领单。"
    return {"ok": True, "message": message, **report}


@app.api_route(
    "/api/verify/current",
    methods=["GET", "POST"],
    tags=["核查"],
    summary="核查当前生效编号的已存口令表（读 SQLite，含领单闸门状态）",
)
def verify_current() -> dict[str, Any]:
    row = repository.get_current_row()
    if row is None:
        return error_response(404, "no_current_sheet", "数据库中还没有任何口令表。")
    return _detail_from_row(row)


# ---------------------------------------------------------------------------
# 口令表修订（SQLite 持久化 + 编号）
# ---------------------------------------------------------------------------

@app.get("/api/revisions", tags=["口令表修订"], summary="列出全部口令表编号")
def list_revisions() -> dict[str, Any]:
    return {"ok": True, "revisions": repository.list_revisions()}


@app.get("/api/revisions/current", tags=["口令表修订"], summary="查看当前生效编号的口令表与核查报告")
def get_current_revision() -> dict[str, Any]:
    row = repository.get_current_row()
    if row is None:
        return error_response(404, "no_current_sheet", "数据库中还没有任何口令表。")
    return _detail_from_row(row)


@app.get("/api/revisions/{number:int}", tags=["口令表修订"], summary="按编号查看口令表与实时核查报告")
def get_revision(number: int) -> dict[str, Any]:
    row = repository.get_revision_row(number)
    if row is None:
        return error_response(404, "revision_not_found", f"口令表编号 {number} 不存在。")
    return _detail_from_row(row)


@app.post("/api/revisions", status_code=201, tags=["口令表修订"], summary="提交修订：无解则退回，可行则生效为新当前编号")
def create_revision(sheet: SheetIn) -> JSONResponse:
    normalized, error = _parse_sheet_or_error(sheet)
    if error is not None:
        return error

    analysis = analyze(normalized)
    if not analysis.solvable:
        # 关键语义：无解修订不写库，原表与领单状态原样沿用。
        return error_response(
            409,
            "revision_infeasible",
            "修订不存在任何合法排法，已退回；当前口令表及其领单状态保持不变。",
            report=analysis.to_report(),
            rollback="rejected_revision_not_persisted",
        )

    row = repository.create_revision(normalized, analysis)
    detail = _detail_from_row(row)
    exposed = bool(analysis.exposures)
    message = (
        f"修订 {row['number']} 已生效并成为当前编号，旧编号即刻停发。"
        + (" 注意：本版仍存在合法露景排法，领单将被拦截，请继续修订。" if exposed
           else " 本版所有合法排法均暗场，可以领单。")
    )
    return JSONResponse(
        status_code=201,
        content={"ok": True, "message": message, **detail},
    )


# 便捷别名：/api/current 与 /api/sheets/...
@app.get("/api/current", tags=["口令表修订"], summary="当前生效口令表（别名）")
def current_alias() -> dict[str, Any]:
    return get_current_revision()


@app.get("/api/sheets/current", tags=["领单"], summary="凭当前编号取口令表（含核查报告）")
def sheet_current_alias() -> dict[str, Any]:
    return get_current_revision()


@app.get("/api/sheets/{number:int}", tags=["领单"], summary="按编号取口令表（含核查报告）")
def sheet_by_number(number: int) -> dict[str, Any]:
    return get_revision(number)


# ---------------------------------------------------------------------------
# 领单
# ---------------------------------------------------------------------------

def _claim(number: int, claimant: str) -> JSONResponse:
    row = repository.get_revision_row(number)
    if row is None:
        repository.record_claim_log(number, claimant, "not_found", {"number": number})
        return error_response(
            404, "revision_not_found", f"口令表编号 {number} 不存在，无法领单。",
            number=number,
        )

    if not row["is_current"]:
        current = repository.get_current_row()
        current_number = current["number"] if current else None
        repository.record_claim_log(
            number, claimant, "stale_number",
            {"number": number, "current_number": current_number},
        )
        return error_response(
            410,
            "old_sheet_stopped",
            f"编号 {number} 不是当前编号（当前为 {current_number}）。"
            "修订生效即停发旧单，不能再凭旧编号领口令表。",
            number=number,
            current_number=current_number,
        )

    sheet = repository.load_sheet(row)
    analysis = analyze(sheet)

    if not analysis.solvable:
        repository.record_claim_log(
            number, claimant, "blocked_infeasible", {"report": analysis.to_report()}
        )
        return error_response(
            409, "revision_infeasible",
            f"当前编号 {number} 的口令表本身无合法排法，不能领单。",
            number=number, report=analysis.to_report(),
        )

    if analysis.exposures:
        report = analysis.to_report()
        repository.record_claim_log(
            number,
            claimant,
            "blocked_exposed",
            {
                "number": number,
                "exposure_count": len(analysis.exposures),
                "exposures": report["exposures"],
            },
        )
        return error_response(
            409,
            "scene_exposed",
            f"当前编号 {number} 存在 {len(analysis.exposures)} 次换景的合法露景排法，"
            "不满足“所有合法排法都让换景留在暗场内”，领单被拒绝；"
            "请按报告中的露景排法修订口令表后重新提交。",
            number=number,
            claim_state=row["claim_state"],
            report=report,
        )

    issued_row, already_claimed = repository.issue_claim(number, claimant)
    if already_claimed:
        repository.record_claim_log(
            number, claimant, "already_claimed",
            {"claimed_at": issued_row["claimed_at"], "claimant": issued_row["claimant"]},
        )

    return JSONResponse(
        status_code=200,
        content={
            "ok": True,
            "message": (
                f"领单成功：编号 {number} 的全部合法排法均保证换景暗场，口令表已发放给 {claimant}。"
                + ("（该编号此前已领过，本次为幂等回执。）" if already_claimed else "")
            ),
            "already_claimed": already_claimed,
            "receipt": {
                "number": number,
                "title": issued_row["title"],
                "claimant": issued_row["claimant"],
                "claimed_at": issued_row["claimed_at"],
                "claim_state": issued_row["claim_state"],
            },
            "guaranteed_dark": True,
            "reference_schedule": analysis.schedule,
            "sheet": sheet.to_dict(),
            "report": analysis.to_report(),
        },
    )


@app.post("/api/claim", tags=["领单"], summary="凭当前编号领口令表（全排法暗场才放行）")
def claim_sheet(body: ClaimIn) -> JSONResponse:
    if body.number is None:
        return error_response(
            422, "missing_number",
            "请求体必须包含 number（要领取的口令表编号）；也可改用 POST /api/revisions/{number}/claim。",
        )
    return _claim(body.number, body.claimant or "舞监")


@app.post("/api/revisions/{number:int}/claim", tags=["领单"], summary="按编号领单（REST 路径）")
def claim_by_revision_path(number: int, body: ClaimIn | None = None) -> JSONResponse:
    claimant = (body.claimant if body is not None else None) or "舞监"
    return _claim(number, claimant)


@app.post("/api/sheets/{number:int}/claim", tags=["领单"], summary="按编号领单（别名路径）")
def claim_by_sheet_path(number: int, body: ClaimIn | None = None) -> JSONResponse:
    claimant = (body.claimant if body is not None else None) or "舞监"
    return _claim(number, claimant)


@app.get("/api/claim-log", tags=["领单"], summary="领单/拒领审计记录")
def claim_log() -> dict[str, Any]:
    return {"ok": True, "logs": repository.list_claim_log()}


# ---------------------------------------------------------------------------
# 首页（演示导航）
# ---------------------------------------------------------------------------

LANDING_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>木偶戏换景暗场核查 · FastAPI</title>
<style>
  body{font-family:-apple-system,"Segoe UI","Noto Sans CJK SC","Microsoft YaHei",sans-serif;
       margin:0;background:#0f1220;color:#e8eaf6;line-height:1.7}
  .wrap{max-width:960px;margin:0 auto;padding:48px 24px 80px}
  h1{font-size:30px;margin:0 0 8px}
  .sub{color:#9fa8da;margin-bottom:32px}
  .cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px;margin:24px 0}
  .card{background:#1a1f3a;border:1px solid #2c3360;border-radius:12px;padding:20px;text-decoration:none;color:#e8eaf6;display:block}
  .card:hover{border-color:#7986cb;transform:translateY(-2px);transition:.15s}
  .card b{font-size:17px;display:block;margin-bottom:6px;color:#c5cae9}
  .card span{color:#9fa8da;font-size:14px}
  h2{font-size:20px;margin:36px 0 12px;border-left:4px solid #7986cb;padding-left:10px}
  pre{background:#11152b;border:1px solid #2c3360;border-radius:10px;padding:16px;overflow:auto;font-size:13px}
  code{color:#b3e5fc}
  table{border-collapse:collapse;width:100%;font-size:14px;background:#1a1f3a;border-radius:10px;overflow:hidden}
  th,td{border:1px solid #2c3360;padding:8px 12px;text-align:left}
  th{background:#232a52;color:#c5cae9}
  .ok{color:#81c784}.warn{color:#ffb74d}.bad{color:#e57373}
  a{color:#9fa8da}
</style>
</head>
<body>
<div class="wrap">
  <h1>🎭 木偶戏换景暗场核查接口</h1>
  <div class="sub">FastAPI + SQLite · 整数秒差分约束求解 · 核查 / 修订 / 领单全流程</div>

  <div class="cards">
    <a class="card" href="/docs"><b>📘 Swagger /docs</b><span>交互式接口演示（推荐）</span></a>
    <a class="card" href="/redoc"><b>📗 ReDoc</b><span>只读接口文档</span></a>
    <a class="card" href="/api/health"><b>❤️ 健康检查</b><span>查看当前编号与数据库路径</span></a>
    <a class="card" href="/api/revisions/current"><b>📋 当前口令表</b><span>1 号演示表 + 实时核查报告</span></a>
  </div>

  <h2>演示流程（在 /docs 中按顺序 Try it out）</h2>
  <pre><code># 1. 核查内置 1 号表（1 号表中换景一存在合法露景排法）
curl -X POST http://localhost:8000/api/verify \\
  -H 'Content-Type: application/json' \\
  -d @examples/sheet_risks.json

# 2. 凭当前编号 1 领单 → 应被 409 拒绝，并返回露景排法中每条口令的时刻
curl -X POST http://localhost:8000/api/claim \\
  -H 'Content-Type: application/json' -d '{"number":1,"claimant":"舞监"}'

# 3. 提交收紧窗口的安全修订 → 生效为 2 号当前编号
curl -X POST http://localhost:8000/api/revisions \\
  -H 'Content-Type: application/json' -d @examples/sheet_safe.json

# 4. 领 2 号单 → 成功（所有合法排法均暗场）
curl -X POST http://localhost:8000/api/claim \\
  -H 'Content-Type: application/json' -d '{"number":2}'

# 5. 再领旧编号 1 → 410 旧单已停发
curl -X POST http://localhost:8000/api/claim \\
  -H 'Content-Type: application/json' -d '{"number":1}'

# 6. 提交无解修订 → 409 退回，当前仍为 2 号且领单状态保持“已领”
curl -X POST http://localhost:8000/api/revisions \\
  -H 'Content-Type: application/json' -d @examples/sheet_infeasible.json</code></pre>

  <h2>主要接口</h2>
  <table>
    <tr><th>方法/路径</th><th>作用</th></tr>
    <tr><td><code>POST /api/verify</code></td><td>核查任意口令表：是否有合法露景排法，返回换景编号与该排法全部口令时刻</td></tr>
    <tr><td><code>POST /api/revisions</code></td><td>提交修订；无解 → 409 退回不写库；可行 → 生成新当前编号</td></tr>
    <tr><td><code>GET /api/revisions</code> / <code>/api/revisions/{n}</code></td><td>编号列表 / 单表详情与实时核查报告</td></tr>
    <tr><td><code>POST /api/claim</code> <code>{"number":n}</code></td><td>凭编号领单；当前编号且全排法暗场才放行</td></tr>
    <tr><td><code>GET /api/claim-log</code></td><td>领单与拒领审计记录</td></tr>
    <tr><td><code>GET /api/rules</code></td><td>约束与暗场判定语义</td></tr>
  </table>

  <h2>判定口径</h2>
  <p>
    暗场包含条件为 <code>开工 ≥ 熄灯</code> 且 <code>收工 ≤ 亮灯</code>（同秒对齐允许）。
    露景存在 ⇔ 存在合法排法满足 <span class="bad">开工 &lt; 熄灯</span> 或
    <span class="bad">收工 &gt; 亮灯</span>（整数秒即差值 ≥ 1）。
    领单要求两个违规分支对每个换景都<span class="ok">不可行</span>。
  </p>
</div>
</body>
</html>
"""


@app.get("/", include_in_schema=False, response_class=HTMLResponse)
def landing() -> HTMLResponse:
    return HTMLResponse(LANDING_HTML)
