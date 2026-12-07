"""装箱试排求解器与规范化的纯断言自测（不依赖服务器）。

运行：.venv/bin/python tests/test_packing.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.packing_demo_data import (  # noqa: E402
    PACKING_BLOCKED_PAYLOAD,
    PACKING_CAPACITY_PAYLOAD,
    PACKING_FEASIBLE_PAYLOAD,
    PACKING_SEALED_PAYLOAD,
)
from app.packing_schemas import (  # noqa: E402
    PackingPlanIn,
    PackingStructureError,
    normalize_packing_plan,
)
from app.packing_solver import (  # noqa: E402
    REASON_CAPACITY,
    REASON_ORDER_CONFLICT,
    REASON_RECORD_CONFLICT,
    REASON_SCENE_UNKNOWN,
    simulate_plan,
    solve_packing,
)

PASS = 0
SCENES = {"SC1": "换景一：台口森林布景", "SC2": "换景二：木偶台"}


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    if not cond:
        raise AssertionError(f"FAIL: {name} {detail}")
    PASS += 1
    print(f"  ✓ {name}")


def plan(payload: dict):
    return normalize_packing_plan(PackingPlanIn.model_validate(payload))


def verify_simulation(analysis, normalized) -> None:
    """对求解结果做独立逐步模拟，任何箱顶违规都会抛 AssertionError。"""
    stacks = {b.box: list(b.opening_stack) for b in analysis.boxes}
    trace = simulate_plan(normalized, analysis.assignments, stacks)
    check("逐步模拟步数等于取还记录数", len(trace) == len(normalized.operations))


def test_feasible_demo() -> None:
    print("test_feasible_demo")
    p = plan(PACKING_FEASIBLE_PAYLOAD)
    a = solve_packing(p, SCENES)
    check("可行示例判定可行", a.feasible, str(a.details))
    check("3 只箱都给出开场清单", len(a.boxes) == 3)
    all_flats = {f.code for f in p.flats}
    stacked = {c for b in a.boxes for c in b.opening_stack}
    check("开场清单覆盖全部 6 片且不重不漏", stacked == all_flats, str(stacked))
    check("每片都有归属箱", set(a.assignments) == all_flats)
    for f in p.flats:
        check(f"景片 {f.code} 归属在可用箱内",
              a.assignments[f.code] in f.allowed_boxes)
    for b in a.boxes:
        cap = next(x.capacity for x in p.boxes if x.code == b.box)
        check(f"箱 {b.box} 总厚度不超容量", b.used_thickness <= cap,
              f"{b.used_thickness}>{cap}")
    check("每次取还都标明了箱子",
          all(o.box in {x.code for x in p.boxes} for o in a.operations))
    check("取还指示条数等于记录数", len(a.operations) == len(p.operations))
    check("换景名称被带入指示", a.operations[0].scene_name == SCENES["SC1"])
    verify_simulation(a, p)


def test_blocked_demo_return_blocks_fetch() -> None:
    print("test_blocked_demo_return_blocks_fetch")
    p = plan(PACKING_BLOCKED_PAYLOAD)
    a = solve_packing(p, SCENES)
    check("还片挡取片判定不可行", not a.feasible)
    check("原因码 order_conflict", a.reason == REASON_ORDER_CONFLICT, a.reason)
    check("给出硬冲突结构", any(
        c["code"] == "return_blocks_next_fetch" for c in a.hard_conflicts),
        str(a.hard_conflicts))
    check("冲突定位到第 5 步取 P1 被 P2 挡住",
          any(c["index"] == 5 and c["flat"] == "P1" and c["blocker"] == "P2"
              for c in a.hard_conflicts), str(a.hard_conflicts))
    check("原因文字可读", bool(a.details) and "挡住" in a.details[0])


def test_sealed_demo_preserves_opening() -> None:
    print("test_sealed_demo_preserves_opening")
    p = plan(PACKING_SEALED_PAYLOAD)
    a = solve_packing(p, SCENES)
    check("封箱示例判定可行", a.feasible, str(a.details))
    b1 = next(b for b in a.boxes if b.box == "B1")
    check("B1 标记为已封箱", b1.sealed is True)
    check("B1 开场清单严格等于封箱清单（顶到底）",
          b1.opening_stack == ["P3", "P1", "P2"], str(b1.opening_stack))
    check("封箱箱不含清单外景片",
          all(c in {"P3", "P1", "P2"} for c in b1.opening_stack))
    others = {c for b in a.boxes if b.box != "B1" for c in b.opening_stack}
    check("其余景片封在 B2/B3", others == {"P4", "P5", "P6"}, str(others))
    check("封箱景片归属锁定 B1",
          all(a.assignments[c] == "B1" for c in ("P3", "P1", "P2")))
    verify_simulation(a, p)


def test_sealed_order_that_conflicts_is_rejected() -> None:
    print("test_sealed_order_that_conflicts_is_rejected")
    # 同箱两片：先取 P1。封箱清单把 P1 压在 P2 下面 => 与取片箱顶要求冲突。
    payload = {
        "flats": [
            {"code": "P1", "thickness": 1, "allowed_boxes": ["B1", "B2"]},
            {"code": "P2", "thickness": 1, "allowed_boxes": ["B1", "B2"]},
        ],
        "boxes": [
            {"code": "B1", "capacity": 10},
            {"code": "B2", "capacity": 10},
        ],
        "sealed_boxes": [{"box": "B1", "sealed_flats": ["P2", "P1"]}],
        "operations": [
            {"scene": "SC1", "action": "fetch", "flat": "P1"},
            {"scene": "SC1", "action": "return", "flat": "P1"},
        ],
    }
    a = solve_packing(plan(payload), SCENES)
    check("封箱顺序与取片冲突 => 不可行", not a.feasible)
    check("归为顺序冲突", a.reason == REASON_ORDER_CONFLICT, a.reason)


def test_capacity_demo() -> None:
    print("test_capacity_demo")
    p = plan(PACKING_CAPACITY_PAYLOAD)
    a = solve_packing(p, SCENES)
    check("容量示例判定不可行", not a.feasible)
    check("原因码 capacity_exceeded", a.reason == REASON_CAPACITY, a.reason)
    check("说明指出 B1 合计厚度超容",
          any("B1" in d and "16" in d for d in a.details),
          str(a.details))


def test_record_conflicts() -> None:
    print("test_record_conflicts")
    base_flats = [
        {"code": "P1", "thickness": 1, "allowed_boxes": ["B1", "B2"]},
        {"code": "P2", "thickness": 1, "allowed_boxes": ["B1", "B2"]},
    ]
    base_boxes = [{"code": "B1", "capacity": 10}, {"code": "B2", "capacity": 10}]

    # 取箱外景片
    a = solve_packing(plan({
        "flats": base_flats, "boxes": base_boxes,
        "operations": [
            {"scene": "SC1", "action": "fetch", "flat": "P1"},
            {"scene": "SC1", "action": "fetch", "flat": "P1"},
        ],
    }), SCENES)
    check("重复取片 => 记录矛盾", not a.feasible and a.reason == REASON_RECORD_CONFLICT)
    check("定位 fetch_while_outside",
          any(c["code"] == "fetch_while_outside" for c in a.hard_conflicts))

    # 还箱内片
    a = solve_packing(plan({
        "flats": base_flats, "boxes": base_boxes,
        "operations": [
            {"scene": "SC1", "action": "return", "flat": "P1"},
        ],
    }), SCENES)
    check("开场即还 => 记录矛盾", not a.feasible and a.reason == REASON_RECORD_CONFLICT)
    check("定位 return_while_inside",
          any(c["code"] == "return_while_inside" for c in a.hard_conflicts))

    # 散场未归箱
    a = solve_packing(plan({
        "flats": base_flats, "boxes": base_boxes,
        "operations": [
            {"scene": "SC1", "action": "fetch", "flat": "P1"},
        ],
    }), SCENES)
    check("散场未归箱 => 记录矛盾", not a.feasible and a.reason == REASON_RECORD_CONFLICT)
    check("定位 not_all_returned",
          any(c["code"] == "not_all_returned" for c in a.hard_conflicts))


def test_unknown_scene() -> None:
    print("test_unknown_scene")
    payload = {
        "flats": [{"code": "P1", "thickness": 1, "allowed_boxes": ["B1", "B2"]}],
        "boxes": [{"code": "B1", "capacity": 10}, {"code": "B2", "capacity": 10}],
        "operations": [
            {"scene": "SC9", "action": "fetch", "flat": "P1"},
            {"scene": "SC9", "action": "return", "flat": "P1"},
        ],
    }
    a = solve_packing(plan(payload), SCENES)
    check("未知换景编号被拒", not a.feasible and a.reason == REASON_SCENE_UNKNOWN)
    check("列出未知编号", a.unknown_scenes == ["SC9"], str(a.unknown_scenes))


def test_opening_order_constraints() -> None:
    print("test_opening_order_constraints")
    # 两片同箱、都先取：先取的必须在上面。
    payload = {
        "flats": [
            {"code": "P1", "thickness": 1, "allowed_boxes": ["B1"]},
            {"code": "P2", "thickness": 1, "allowed_boxes": ["B1"]},
        ],
        "boxes": [{"code": "B1", "capacity": 10}, {"code": "B2", "capacity": 10}],
        "operations": [
            {"scene": "SC1", "action": "fetch", "flat": "P1"},
            {"scene": "SC1", "action": "fetch", "flat": "P2"},
            {"scene": "SC1", "action": "return", "flat": "P2"},
            {"scene": "SC1", "action": "return", "flat": "P1"},
        ],
    }
    p = plan(payload)
    a = solve_packing(p, SCENES)
    check("连续取两片可行", a.feasible, str(a.details))
    b1 = next(b for b in a.boxes if b.box == "B1")
    check("开场 P1 在 P2 上面",
          b1.opening_stack.index("P1") < b1.opening_stack.index("P2"),
          str(b1.opening_stack))
    verify_simulation(a, p)


def test_repeated_fetch_return_same_flat() -> None:
    print("test_repeated_fetch_return_same_flat")
    payload = {
        "flats": [
            {"code": "P1", "thickness": 2, "allowed_boxes": ["B1", "B2"]},
            {"code": "P2", "thickness": 3, "allowed_boxes": ["B1"]},
        ],
        "boxes": [{"code": "B1", "capacity": 10}, {"code": "B2", "capacity": 10}],
        "operations": [
            {"scene": "SC1", "action": "fetch", "flat": "P1"},
            {"scene": "SC1", "action": "return", "flat": "P1"},
            {"scene": "SC1", "action": "fetch", "flat": "P1"},
            {"scene": "SC2", "action": "return", "flat": "P1"},
            {"scene": "SC2", "action": "fetch", "flat": "P2"},
            {"scene": "SC2", "action": "return", "flat": "P2"},
        ],
    }
    p = plan(payload)
    a = solve_packing(p, SCENES)
    check("同片多次取还可行", a.feasible, str(a.details))
    verify_simulation(a, p)


def test_inert_flats_must_be_packed() -> None:
    print("test_inert_flats_must_be_packed")
    payload = {
        "flats": [
            {"code": "P1", "thickness": 1, "allowed_boxes": ["B1", "B2"]},
            {"code": "P9", "thickness": 4, "allowed_boxes": ["B2"]},
        ],
        "boxes": [{"code": "B1", "capacity": 10}, {"code": "B2", "capacity": 10}],
        "operations": [
            {"scene": "SC1", "action": "fetch", "flat": "P1"},
            {"scene": "SC1", "action": "return", "flat": "P1"},
        ],
    }
    p = plan(payload)
    a = solve_packing(p, SCENES)
    check("含惰性片仍可行", a.feasible, str(a.details))
    stacked = {c for b in a.boxes for c in b.opening_stack}
    check("从不取还的 P9 也必须在开场箱内", "P9" in stacked)


def test_structure_validation() -> None:
    print("test_structure_validation")

    def expect_error(payload, needle):
        try:
            normalize_packing_plan(PackingPlanIn.model_validate(payload))
        except PackingStructureError as exc:
            check(f"结构错误被识别（{needle}）", any(needle in e for e in exc.errors), str(exc.errors))
            return
        raise AssertionError(f"FAIL: 应拒绝的载荷被接受（{needle}）")

    expect_error({
        "flats": [{"code": "P1", "thickness": 1, "allowed_boxes": ["B1"]},
                  {"code": "P1", "thickness": 1, "allowed_boxes": ["B1"]}],
        "boxes": [{"code": "B1", "capacity": 10}, {"code": "B2", "capacity": 10}],
        "operations": [{"scene": "SC1", "action": "fetch", "flat": "P1"}],
    }, "景片编号重复")

    expect_error({
        "flats": [{"code": "P1", "thickness": 1, "allowed_boxes": ["BX"]}],
        "boxes": [{"code": "B1", "capacity": 10}, {"code": "B2", "capacity": 10}],
        "operations": [{"scene": "SC1", "action": "fetch", "flat": "P1"}],
    }, "不在箱子列表")

    expect_error({
        "flats": [{"code": "P1", "thickness": 1, "allowed_boxes": ["B1", "B2"]}],
        "boxes": [{"code": "B1", "capacity": 10}, {"code": "B2", "capacity": 10}],
        "sealed_boxes": [{"box": "B1", "sealed_flats": ["P1", "P1"]}],
        "operations": [{"scene": "SC1", "action": "fetch", "flat": "P1"}],
    }, "重复")

    expect_error({
        "flats": [{"code": "P1", "thickness": 1, "allowed_boxes": ["B2"]}],
        "boxes": [{"code": "B1", "capacity": 10}, {"code": "B2", "capacity": 10}],
        "sealed_boxes": [{"box": "B1", "sealed_flats": ["P1"]}],
        "operations": [{"scene": "SC1", "action": "fetch", "flat": "P1"}],
    }, "可用箱子不含")


def test_chinese_aliases_and_actions() -> None:
    print("test_chinese_aliases_and_actions")
    payload = {
        "试排名称": "中文别名",
        "景片": [
            {"景片编号": "甲", "厚度": 2, "可用箱子": ["一号", "二号"]},
            {"景片编号": "乙", "厚度": 3, "可用箱子": ["一号"]},
        ],
        "箱子": [
            {"箱子编号": "一号", "可叠总厚度": 10},
            {"箱子编号": "二号", "可叠总厚度": 10},
        ],
        "封箱": [],
        "取还顺序": [
            {"换景编号": "SC1", "动作": "取", "景片编号": "甲"},
            {"换景编号": "SC1", "动作": "还", "景片编号": "甲"},
        ],
    }
    p = normalize_packing_plan(PackingPlanIn.model_validate(payload))
    check("中文键规范化", p.title == "中文别名" and p.flats[0].code == "甲")
    check("中文动作规范化为 fetch/return",
          [o.action for o in p.operations] == ["fetch", "return"])
    a = solve_packing(p, SCENES)
    check("中文别名载荷可试排且可行", a.feasible, str(a.details))


def test_max_scale_performance() -> None:
    print("test_max_scale_performance")
    # 12 片 × 3 箱，全部互相同箱竞争，制造较大搜索空间，验证毫秒级返回。
    flats = [
        {"code": f"P{i}", "thickness": 1, "allowed_boxes": ["B1", "B2", "B3"]}
        for i in range(1, 13)
    ]
    boxes = [
        {"code": "B1", "capacity": 4},
        {"code": "B2", "capacity": 4},
        {"code": "B3", "capacity": 4},
    ]
    operations = []
    for i in range(1, 13):
        operations.append({"scene": "SC1", "action": "fetch", "flat": f"P{i}"})
    for i in range(12, 0, -1):
        operations.append({"scene": "SC2", "action": "return", "flat": f"P{i}"})
    p = plan({"flats": flats, "boxes": boxes, "operations": operations})
    t0 = time.perf_counter()
    a = solve_packing(p, SCENES)
    elapsed_ms = (time.perf_counter() - t0) * 1000
    check("12 片规模可解", a.feasible, str(a.details))
    check(f"求解在 500ms 内完成（实测 {elapsed_ms:.1f}ms）", elapsed_ms < 500)
    verify_simulation(a, p)


def test_capacity_tight_but_feasible() -> None:
    print("test_capacity_tight_but_feasible")
    payload = {
        "flats": [
            {"code": "P1", "thickness": 6, "allowed_boxes": ["B1", "B2"]},
            {"code": "P2", "thickness": 6, "allowed_boxes": ["B1", "B2"]},
            {"code": "P3", "thickness": 8, "allowed_boxes": ["B1", "B2"]},
        ],
        "boxes": [{"code": "B1", "capacity": 12}, {"code": "B2", "capacity": 12}],
        "operations": [
            {"scene": "SC1", "action": "fetch", "flat": "P3"},
            {"scene": "SC1", "action": "return", "flat": "P3"},
        ],
    }
    p = plan(payload)
    a = solve_packing(p, SCENES)
    check("贴边容量可行（6+6 与 8）", a.feasible, str(a.details))
    for b in a.boxes:
        check(f"箱 {b.box} 用满不超限", b.used_thickness <= b.capacity)
    verify_simulation(a, p)


if __name__ == "__main__":
    test_feasible_demo()
    test_blocked_demo_return_blocks_fetch()
    test_sealed_demo_preserves_opening()
    test_sealed_order_that_conflicts_is_rejected()
    test_capacity_demo()
    test_record_conflicts()
    test_unknown_scene()
    test_opening_order_constraints()
    test_repeated_fetch_return_same_flat()
    test_inert_flats_must_be_packed()
    test_structure_validation()
    test_chinese_aliases_and_actions()
    test_max_scale_performance()
    test_capacity_tight_but_feasible()
    print(f"\n全部装箱试排断言通过：{PASS} 项")
