"""口令表修订与领单的持久化操作。"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from .db import db_session, write_lock
from .schemas import NormalizedSheet
from .solver import Analysis


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row_to_summary(row: Any) -> dict[str, Any]:
    return {
        "number": row["number"],
        "title": row["title"],
        "is_current": bool(row["is_current"]),
        "claim_state": row["claim_state"],
        "claimant": row["claimant"],
        "claimed_at": row["claimed_at"],
        "created_at": row["created_at"],
        "cue_count": row["cue_count"],
        "constraint_count": row["constraint_count"],
        "scene_count": row["scene_count"],
    }


def list_revisions() -> list[dict[str, Any]]:
    sql = """
        SELECT r.*,
               (SELECT COUNT(*) FROM cue c WHERE c.revision_id = r.id) AS cue_count,
               (SELECT COUNT(*) FROM cue_constraint k WHERE k.revision_id = r.id) AS constraint_count,
               (SELECT COUNT(*) FROM scene_change s WHERE s.revision_id = r.id) AS scene_count
        FROM revision r
        ORDER BY r.number DESC
    """
    with db_session() as conn:
        rows = conn.execute(sql).fetchall()
    return [_row_to_summary(r) for r in rows]


def get_revision_row(number: int) -> dict[str, Any] | None:
    sql = """
        SELECT r.*,
               (SELECT COUNT(*) FROM cue c WHERE c.revision_id = r.id) AS cue_count,
               (SELECT COUNT(*) FROM cue_constraint k WHERE k.revision_id = r.id) AS constraint_count,
               (SELECT COUNT(*) FROM scene_change s WHERE s.revision_id = r.id) AS scene_count
        FROM revision r WHERE r.number = ?
    """
    with db_session() as conn:
        row = conn.execute(sql, (number,)).fetchone()
    return dict(row) if row else None


def get_current_row() -> dict[str, Any] | None:
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT r.*,
                   (SELECT COUNT(*) FROM cue c WHERE c.revision_id = r.id) AS cue_count,
                   (SELECT COUNT(*) FROM cue_constraint k WHERE k.revision_id = r.id) AS constraint_count,
                   (SELECT COUNT(*) FROM scene_change s WHERE s.revision_id = r.id) AS scene_count
            FROM revision r WHERE r.is_current = 1
            LIMIT 1
            """
        ).fetchone()
    return dict(row) if row else None


def load_sheet(row: dict[str, Any]) -> NormalizedSheet:
    return NormalizedSheet.from_dict(json.loads(row["payload_json"]))


def load_check_report(row: dict[str, Any]) -> dict[str, Any] | None:
    if not row.get("check_json"):
        return None
    return json.loads(row["check_json"])


def create_revision(sheet: NormalizedSheet, analysis: Analysis) -> dict[str, Any]:
    """落库一份已通过基础可行性核查的修订，并令其成为当前编号。

    调用方必须先确认 ``analysis.solvable``；无解修订不会走到这里，
    因此原表与原领单状态保持不变。
    """
    report = analysis.to_report()
    with write_lock, db_session() as conn:
        number = conn.execute("SELECT COALESCE(MAX(number), 0) + 1 AS n FROM revision").fetchone()["n"]

        # 修订生效：旧编号立即停发（is_current 全部清零）。
        conn.execute("UPDATE revision SET is_current = 0 WHERE is_current = 1")

        now = utcnow_iso()
        cursor = conn.execute(
            """
            INSERT INTO revision
                (number, title, is_current, claim_state, claimant, claimed_at,
                 created_at, payload_json, check_json)
            VALUES (?, ?, 1, 'open', NULL, NULL, ?, ?, ?)
            """,
            (
                number,
                sheet.title,
                now,
                json.dumps(sheet.to_dict(), ensure_ascii=False),
                json.dumps(report, ensure_ascii=False),
            ),
        )
        revision_id = cursor.lastrowid

        for position, cue in enumerate(sheet.cues):
            conn.execute(
                """INSERT INTO cue (revision_id, code, name, earliest, latest, position)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (revision_id, cue.code, cue.name, cue.earliest, cue.latest, position),
            )

        for position, constraint in enumerate(sheet.constraints):
            conn.execute(
                """INSERT INTO cue_constraint
                       (revision_id, before_code, after_code, min_interval, position)
                   VALUES (?, ?, ?, ?, ?)""",
                (revision_id, constraint.before, constraint.after,
                 constraint.min_interval, position),
            )

        for position, scene in enumerate(sheet.scene_changes):
            conn.execute(
                """INSERT INTO scene_change
                       (revision_id, code, name, start_code, finish_code,
                        lights_out_code, lights_on_code, position)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (revision_id, scene.code, scene.name, scene.start, scene.finish,
                 scene.lights_out, scene.lights_on, position),
            )

        row = conn.execute(
            """
            SELECT r.*,
                   (SELECT COUNT(*) FROM cue c WHERE c.revision_id = r.id) AS cue_count,
                   (SELECT COUNT(*) FROM cue_constraint k WHERE k.revision_id = r.id) AS constraint_count,
                   (SELECT COUNT(*) FROM scene_change s WHERE s.revision_id = r.id) AS scene_count
            FROM revision r WHERE r.id = ?
            """,
            (revision_id,),
        ).fetchone()
        return dict(row)


def record_claim_log(
    revision_number: int,
    claimant: str,
    result: str,
    detail: dict[str, Any] | None = None,
) -> None:
    with write_lock, db_session() as conn:
        conn.execute(
            """INSERT INTO claim_log (revision_number, claimant, result, detail_json, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (
                revision_number,
                claimant,
                result,
                json.dumps(detail or {}, ensure_ascii=False),
                utcnow_iso(),
            ),
        )


def list_claim_log(limit: int = 100) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM claim_log ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        if item.get("detail_json"):
            try:
                item["detail"] = json.loads(item.pop("detail_json"))
            except json.JSONDecodeError:
                item["detail"] = None
        result.append(item)
    return result


def issue_claim(number: int, claimant: str) -> tuple[dict[str, Any] | None, bool]:
    """把当前编号置为已领单。

    返回 ``(revision_row, already_claimed)``；编号不存在返回 ``(None, False)``。
    已领单的编号重复领取时幂等返回原记录，不重复写状态/日志。
    """
    with write_lock, db_session() as conn:
        row = conn.execute("SELECT * FROM revision WHERE number = ?", (number,)).fetchone()
        if row is None:
            return None, False
        row_dict = dict(row)
        if row_dict["claim_state"] == "claimed":
            return row_dict, True

        claimed_at = utcnow_iso()
        conn.execute(
            "UPDATE revision SET claim_state = 'claimed', claimant = ?, claimed_at = ? WHERE id = ?",
            (claimant, claimed_at, row_dict["id"]),
        )
        log_cursor = conn.execute(
            """INSERT INTO claim_log (revision_number, claimant, result, detail_json, created_at)
               VALUES (?, ?, 'issued', ?, ?)""",
            (
                number,
                claimant,
                json.dumps({"claimed_at": claimed_at}, ensure_ascii=False),
                claimed_at,
            ),
        )
        updated = conn.execute("SELECT * FROM revision WHERE id = ?", (row_dict["id"],)).fetchone()
        return dict(updated), False
