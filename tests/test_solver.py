"""求解器与业务判定的纯断言自测（不依赖服务器）。

运行：.venv/bin/python tests/test_solver.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.demo_data import INFEASIBLE_PAYLOAD, RISK_PAYLOAD, SAFE_PAYLOAD  # noqa: E402
from app.schemas import SheetIn, normalize_sheet  # noqa: E402
from app.solver import analyze, validate_assignment  # noqa: E402

PASS = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    if not cond:
        raise AssertionError(f"FAIL: {name} {detail}")
    PASS += 1
    print(f"  ✓ {name}")


def sheet(payload: dict):
    return normalize_sheet(SheetIn.model_validate(payload))


def test_basic_window_and_gap() -> None:
    print("test_basic_window_and_gap")
    s = sheet({
        "cues": [
            {"code": "A", "earliest": 0, "latest": 5},
            {"code": "B", "earliest": 10, "latest": 20},
        ],
        "constraints": [{"before": "A", "after": "B", "min_interval": 5}],
    })
    a = analyze(s)
    check("基础可行", a.solvable)
    check("返回排法覆盖全部口令", set(a.schedule) == {"A", "B"}, str(a.schedule))
    check("排法通过独立复核", validate_assignment(a.schedule, s) is None)
    check("无换景 => all_dark", a.all_dark is True)


def test_contradictory_window() -> None:
    print("test_contradictory_window")
    s = sheet({"cues": [{"code": "X", "earliest": 100, "latest": 10}]})
    a = analyze(s)
    check("最早>最晚 => 无解", not a.solvable)
    check("给出正环冲突", a.conflict is not None and a.conflict["type"] == "positive_cycle")


def test_gap_contradiction() -> None:
    print("test_gap_contradiction")
    # B 最晚 2；约束 B -> A 间隔 5；A 最早 0、最晚 2 => A >= B+5 >= 5 与 A<=2 矛盾
    s = sheet({
        "cues": [
            {"code": "A", "earliest": 0, "latest": 2},
            {"code": "B", "earliest": 0, "latest": 2},
        ],
        "constraints": [{"before": "B", "after": "A", "min_interval": 5}],
    })
    a = analyze(s)
    check("间隔矛盾 => 无解", not a.solvable, str(a.conflict))


def test_risk_seed_exposes_sc1_only() -> None:
    print("test_risk_seed_exposes_sc1_only")
    s = sheet(RISK_PAYLOAD)
    a = analyze(s)
    check("演示1号表基础可行", a.solvable, str(a.conflict))
    check("存在露景", not a.all_dark)
    codes = {sc.code: sc for sc in a.scenes}
    check("两个换景都被分析", set(codes) == {"SC1", "SC2"})
    check("SC1 露景", codes["SC1"].exposed is True)
    check("SC2 全窗口锁死为暗场", codes["SC2"].exposed is False)
    sc1 = codes["SC1"]
    check("SC1 违规类型为开工早于熄灯",
          sc1.violation == "start_before_lights_out", sc1.violation)
    w = sc1.witness
    check("露景排法列出每条口令时刻（11 条）", w is not None and len(w) == len(s.cues), str(w))
    check("露景排法满足全部基础约束", validate_assignment(w, s) is None)
    check("见证确实违反暗场包含",
          w["S1"] < w["LO1"] or w["LF1"] > w["ON1"], str(w))
    check("见证中开工早于收工", w["S1"] < w["LF1"])
    check("见证中熄灯早于亮灯", w["LO1"] < w["ON1"])
    check("每个时刻都是整数", all(isinstance(v, int) for v in w.values()))
    print("    SC1 witness =", w)


def test_safe_revision_all_dark() -> None:
    print("test_safe_revision_all_dark")
    s = sheet(SAFE_PAYLOAD)
    a = analyze(s)
    check("安全修订基础可行", a.solvable, str(a.conflict))
    check("所有换景所有排法均暗场", a.all_dark)
    for sc in a.scenes:
        check(f"{sc.code} 无露景分支", sc.exposed is False, sc.to_dict())
    check("基础参考排法通过复核", validate_assignment(a.schedule, s) is None)
    check("暗场参考排法存在且通过复核",
          a.dark_schedule is not None and validate_assignment(a.dark_schedule, s) is None)
    # 边界同秒对齐应出现在某个合法排法中（BF 解不强制取边界，这里直接验证窗口允许相等）
    check("S1 最早 == LO1 最晚（允许同秒开工/熄灯）",
          next(c for c in s.cues if c.code == "S1").earliest
          == next(c for c in s.cues if c.code == "LO1").latest)
    check("LF1 最晚 == ON1 最早（允许同秒收工/亮灯）",
          next(c for c in s.cues if c.code == "LF1").latest
          == next(c for c in s.cues if c.code == "ON1").earliest)


def test_infeasible_payload() -> None:
    print("test_infeasible_payload")
    a = analyze(sheet(INFEASIBLE_PAYLOAD))
    check("无解修订被识别", not a.solvable and a.conflict is not None)


def test_boundary_equalities_are_dark() -> None:
    print("test_boundary_equalities_are_dark")
    # 精确同秒：开工==熄灯==10，收工==亮灯==20；四条口令窗口都允许。
    s = sheet({
        "cues": [
            {"code": "S", "earliest": 10, "latest": 10},
            {"code": "O", "earliest": 10, "latest": 10},
            {"code": "F", "earliest": 20, "latest": 20},
            {"code": "N", "earliest": 20, "latest": 20},
        ],
        "scene_changes": [
            {"code": "SC", "name": "边界", "start": "S", "finish": "F",
             "lights_out": "O", "lights_on": "N"}
        ],
    })
    a = analyze(s)
    check("同秒对齐表可行", a.solvable, str(a.conflict))
    check("同秒熄灯可开工、同秒收工可亮灯 => 判为暗场", a.all_dark, a.to_report())


def test_branch_b_exposure() -> None:
    print("test_branch_b_exposure")
    # 只构造收工晚于亮灯的可能性：ON 窗口 [10,12]，F 窗口 [11,15]，
    # 且 S<F、O<N 容易满足。
    s = sheet({
        "cues": [
            {"code": "S", "earliest": 0, "latest": 5},
            {"code": "O", "earliest": 0, "latest": 8},
            {"code": "N", "earliest": 10, "latest": 12},
            {"code": "F", "earliest": 11, "latest": 15},
        ],
        "scene_changes": [
            {"code": "SC", "start": "S", "finish": "F",
             "lights_out": "O", "lights_on": "N"}
        ],
    })
    a = analyze(s)
    sc = a.scenes[0]
    check("存在露景", sc.exposed)
    check("至少一个违规分支可行",
          sc.branch_start_before_off or sc.branch_finish_after_on)
    check("见证通过复核", validate_assignment(sc.witness, s) is None)
    print("    witness =", sc.witness, "violation =", sc.violation)


def test_strict_alias_and_chinese_keys() -> None:
    print("test_alias_tolerance")
    payload = {
        "口令表名称": "别名测试",
        "口令": [
            {"口令编号": "A", "口令名称": "甲", "最早": 0, "最晚": 3},
            {"口令编号": "B", "口令名称": "乙", "最早": 5, "最晚": 9},
        ],
        "约束": [{"先口令": "A", "后口令": "B", "最小间隔秒": 2, "严格先后": True}],
        "换景": [{
            "编号": "SC", "换景名称": "景",
            "开工口令": "A", "收工口令": "B",
            "熄灯口令": "A", "亮灯口令": "B",
        }],
    }
    s = normalize_sheet(SheetIn.model_validate(payload))
    check("中文键规范化", s.title == "别名测试" and s.cues[0].code == "A")
    check("strict 使间隔变为 3", s.constraints[0].min_interval == 3)
    a = analyze(s)
    check("别名表可核查", a.solvable, str(a.conflict))


if __name__ == "__main__":
    test_basic_window_and_gap()
    test_contradictory_window()
    test_gap_contradiction()
    test_risk_seed_exposes_sc1_only()
    test_safe_revision_all_dark()
    test_infeasible_payload()
    test_boundary_equalities_are_dark()
    test_branch_b_exposure()
    test_strict_alias_and_chinese_keys()
    print(f"\n全部求解器断言通过：{PASS} 项")
