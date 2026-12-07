"""首次启动时写入演示 1 号口令表（含一处露景风险，供 /docs 走查）。"""

from __future__ import annotations

from . import repository
from .db import init_db, db_session
from .demo_data import RISK_PAYLOAD
from .schemas import SheetIn, normalize_sheet
from .solver import analyze


def seed_demo_if_empty() -> bool:
    """数据库为空时写入演示表；返回是否本次写入。"""
    with db_session() as conn:
        count = conn.execute("SELECT COUNT(*) AS c FROM revision").fetchone()["c"]
    if count > 0:
        return False

    sheet_in = SheetIn.model_validate(RISK_PAYLOAD)
    sheet = normalize_sheet(sheet_in)
    analysis = analyze(sheet)
    if not analysis.solvable:  # 演示数据本身必须合法
        raise RuntimeError("内置演示口令表基础约束无解，请检查 app/demo_data.py")
    repository.create_revision(sheet, analysis)
    return True


def bootstrap() -> None:
    init_db()
    seed_demo_if_empty()
