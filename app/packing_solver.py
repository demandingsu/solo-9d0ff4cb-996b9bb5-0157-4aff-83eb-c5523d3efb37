"""巡演薄景片「装箱试排」求解器。

业务口径
--------
1. 开场时所有景片都在箱内，且每只箱内叠放（有箱顶/箱底顺序），
   箱内景片厚度之和不得超过该箱可叠总厚度。
2. 每片景片在开场被分配到一只它**可用**的箱子；取片只从其所在箱的箱顶取，
   还片只能**叠回原箱箱顶**（景片不会换箱）。
3. 取还按提交顺序逐条执行：
   - ``fetch``：景片当前必须在箱内且位于箱顶，否则该次取片无法执行；
   - ``return``：景片当前必须在箱外，还回后位于原箱箱顶。
   同一片景片可多次取还；散场时所有景片必须全数归箱。
4. 已封好的箱子：其从顶到底清单即该箱**固定的开场装法**（顺序与归属都锁定），
   清单外的景片不能再装入该箱。
5. 输出各箱开场从顶到底的清单，并为每次换景取还标明该找哪只箱；
   若取还记录自相矛盾或不存在能用的装法，给出原因。

算法
----
取还顺序是固定的，决定装法的自由度只有两个：

* **归属**：每片未封箱景片选一只可用箱（封箱景片归属已定）；
* **箱内开场顺序**：每只箱内景片的初始叠放次序（封箱箱顺序已定）。

对任意一份归属，按取还序列模拟即可得到每个箱内的**开场先后约束**
（取片时仍在箱内的景片之间，谁必须在谁上面）。约束成环即该归属不可行；
无环时拓扑序就是一份合法开场清单。再叠加封箱固定顺序与容量约束。

未封箱景片的归属用带回溯的深度优先枚举（容量与封箱排他性剪枝，
并对“箱内景片集合”做记忆化），规模至多 12 片 × 3 箱，毫秒级完成，无外部求解器。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .packing_schemas import (
    FETCH,
    RETURN,
    Box,
    Flat,
    NormalizedPackingPlan,
    PackingOperation,
    SealedBox,
)

# ---- 原因码 ----
REASON_RECORD_CONFLICT = "record_conflict"
REASON_CAPACITY = "capacity_exceeded"
REASON_ORDER_CONFLICT = "order_conflict"
REASON_SCENE_UNKNOWN = "unknown_scene"

REASON_DESC = {
    REASON_RECORD_CONFLICT: "取还记录自相矛盾（取箱外片、还箱内片或散场未归箱），任何装法都无法执行。",
    REASON_CAPACITY: "不存在满足可用箱子与可叠总厚度限制的装箱归属。",
    REASON_ORDER_CONFLICT: "装箱归属与容量都满足，但开场叠放次序无法同时满足全部取片的箱顶要求。",
    REASON_SCENE_UNKNOWN: "取还记录引用了口令表中不存在的换景编号。",
}


@dataclass
class BoxResult:
    box: str
    box_name: str
    sealed: bool
    capacity: int
    used_thickness: int
    opening_stack: list[str]  # 从箱顶到箱底

    def to_dict(self) -> dict[str, Any]:
        return {
            "box": self.box,
            "box_name": self.box_name,
            "sealed": self.sealed,
            "capacity": self.capacity,
            "used_thickness": self.used_thickness,
            "free_thickness": self.capacity - self.used_thickness,
            "opening_stack_top_to_bottom": list(self.opening_stack),
        }


@dataclass
class OperationResult:
    index: int
    scene: str
    scene_name: str
    action: str
    flat: str
    box: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "scene": self.scene,
            "scene_name": self.scene_name,
            "action": self.action,
            "action_cn": "取片" if self.action == FETCH else "还片",
            "flat": self.flat,
            "box": self.box,
            "instruction": (
                f"第{self.index}步（{self.scene} {self.scene_name}）"
                f"{'从' if self.action == FETCH else '叠回'}箱 {self.box} 箱顶"
                f"{'取' if self.action == FETCH else '还'}景片 {self.flat}"
            ),
        }


@dataclass
class PackingAnalysis:
    feasible: bool
    reason: str | None = None
    reason_desc: str | None = None
    details: list[str] = field(default_factory=list)
    boxes: list[BoxResult] = field(default_factory=list)
    operations: list[OperationResult] = field(default_factory=list)
    assignments: dict[str, str] = field(default_factory=dict)
    hard_conflicts: list[dict[str, Any]] = field(default_factory=list)
    scene_map: dict[str, str] = field(default_factory=dict)
    checked_scene_codes: list[str] = field(default_factory=list)
    unknown_scenes: list[str] = field(default_factory=list)

    def to_report(self) -> dict[str, Any]:
        return {
            "feasible": self.feasible,
            "reason": self.reason,
            "reason_desc": self.reason_desc,
            "details": list(self.details),
            "hard_conflicts": list(self.hard_conflicts),
            "checked_scene_codes": list(self.checked_scene_codes),
            "unknown_scene_codes": list(self.unknown_scenes),
            "assignments": dict(self.assignments),
            "boxes": [b.to_dict() for b in self.boxes],
            "operations": [o.to_dict() for o in self.operations],
        }


# ---------------------------------------------------------------------------
# 第一阶段：取还记录本身的矛盾（与装法无关）
# ---------------------------------------------------------------------------

def check_record_conflicts(
    plan: NormalizedPackingPlan,
) -> tuple[list[str], list[dict[str, Any]]]:
    """模拟“在箱/在外”状态，检查取箱外片、还箱内片、散场未归箱。

    返回 (文字原因列表, 结构化冲突列表)。
    """
    details: list[str] = []
    conflicts: list[dict[str, Any]] = []
    outside: set[str] = set()

    for op in plan.operations:
        if op.action not in (FETCH, RETURN):
            continue  # 结构校验阶段已拒绝未知动作
        if op.action == FETCH:
            if op.flat in outside:
                msg = (
                    f"第 {op.index} 步要求取景片 {op.flat}，但它此前已被取走、"
                    "尚未还回（景片在箱外，无法再从箱顶取）"
                )
                details.append(msg)
                conflicts.append(
                    {"index": op.index, "flat": op.flat, "action": FETCH,
                     "code": "fetch_while_outside", "message": msg}
                )
            else:
                outside.add(op.flat)
        else:  # RETURN
            if op.flat not in outside:
                msg = (
                    f"第 {op.index} 步要求还景片 {op.flat}，但它当前就在箱内"
                    "（开场即在箱中或上一手已经还过），不能重复叠回"
                )
                details.append(msg)
                conflicts.append(
                    {"index": op.index, "flat": op.flat, "action": RETURN,
                     "code": "return_while_inside", "message": msg}
                )
            else:
                outside.discard(op.flat)

    not_returned = sorted(outside)
    if not_returned:
        msg = f"散场时仍有景片未归箱：{ '、'.join(not_returned) }（要求全数归箱）"
        details.append(msg)
        conflicts.append(
            {"index": None, "flats": not_returned,
             "code": "not_all_returned", "message": msg}
        )
    return details, conflicts


# ---------------------------------------------------------------------------
# 第二阶段：给定归属，推导每只箱的开场先后约束并判定可行
# ---------------------------------------------------------------------------

def _derive_order_constraints(
    plan: NormalizedPackingPlan, assignment: dict[str, str]
) -> tuple[dict[str, set[tuple[str, str]]], list[dict[str, Any]]]:
    """按取还序列推导每只箱内“开场叠放”的先后约束。

    约束 ``(a, b)`` 表示开场时景片 a 必须在景片 b 上面。
    取片时若发现两片当前的上下关系已被历史还片动作反转（典型：还片挡住下次取片），
    则产生与任何开场顺序都不相容的硬冲突。
    """
    constraints: dict[str, set[tuple[str, str]]] = {b.code: set() for b in plan.boxes}
    hard_conflicts: list[dict[str, Any]] = []

    # 每片最近一次“还回”的步数（None=本场内还没还过，保持开场相对关系）
    last_return: dict[str, int | None] = {f.code: None for f in plan.flats}
    outside: set[str] = set()

    for op in plan.operations:
        a = op.flat
        box_a = assignment[a]
        if op.action == FETCH:
            if a in outside:
                # 记录矛盾已在第一阶段报告，这里跳过模拟。
                continue
            # 此刻与 a 同箱且仍在箱内的每片 b，取片要求 a 在 b 上面。
            for b in plan.flats:
                if b.code == a or assignment[b.code] != box_a or b.code in outside:
                    continue
                if last_return[a] is None and last_return[b.code] is None:
                    # 两片都保持开场相对关系 => 开场 a 必须在 b 上。
                    constraints[box_a].add((a, b.code))
                elif last_return[a] is not None and (
                    last_return[b.code] is None
                    or last_return[a] > last_return[b.code]
                ):
                    # a 比 b 更晚还回（或 b 没动过），a 此刻天然在 b 上面，无约束。
                    pass
                else:
                    # b 比 a 更晚还回 => b 在 a 上面，取片被挡，任何开场顺序都救不了。
                    msg = (
                        f"第 {op.index} 步要从箱 {box_a} 箱顶取 {a}，"
                        f"但景片 {b.code} 在第 {last_return[b.code]} 步还回并压在它上面"
                        "（还片挡住下次取片），任何开场装法都无法执行该取片"
                    )
                    hard_conflicts.append({
                        "index": op.index,
                        "flat": a,
                        "blocker": b.code,
                        "box": box_a,
                        "code": "return_blocks_next_fetch",
                        "message": msg,
                    })
            outside.add(a)
        else:  # RETURN
            if a not in outside:
                continue
            outside.discard(a)
            last_return[a] = op.index

    return constraints, hard_conflicts


def _topo_order(
    members: list[str],
    constraints: set[tuple[str, str]],
    fixed_order: list[str] | None,
) -> list[str] | None:
    """在给定成员与“a 必须在 b 上面”约束下求一个从顶到底的顺序。

    ``fixed_order`` 给定时（封箱），结果必须与该顺序完全一致，
    即检查固定顺序是否满足全部约束。
    """
    member_set = set(members)
    pairs = [(a, b) for (a, b) in constraints if a in member_set and b in member_set]

    if fixed_order is not None:
        position = {code: i for i, code in enumerate(fixed_order)}
        if set(fixed_order) != member_set:
            return None
        for a, b in pairs:
            if position[a] >= position[b]:
                return None
        return list(fixed_order)

    # 拓扑排序：边 a -> b 表示 a 必须在 b 前面（更靠箱顶）。
    indeg: dict[str, int] = {m: 0 for m in members}
    adj: dict[str, list[str]] = {m: [] for m in members}
    for a, b in pairs:
        adj[a].append(b)
        indeg[b] += 1

    # 每次取编号最小的零入度节点，保证输出确定、便于核对。
    ready = sorted(m for m in members if indeg[m] == 0)
    order: list[str] = []
    while ready:
        node = ready.pop(0)
        order.append(node)
        for nxt in adj[node]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                ready.append(nxt)
                ready.sort()
    if len(order) != len(members):
        return None
    return order


def evaluate_assignment(
    plan: NormalizedPackingPlan,
    assignment: dict[str, str],
    sealed_map: dict[str, str],
    fixed_stacks: dict[str, list[str]],
) -> tuple[dict[str, list[str]] | None, list[dict[str, Any]]]:
    """判定一份完整归属是否可行；可行返回 {箱: 开场从顶到底清单}。"""
    constraints, hard_conflicts = _derive_order_constraints(plan, assignment)
    if hard_conflicts:
        return None, hard_conflicts

    result: dict[str, list[str]] = {}
    for box in plan.boxes:
        members = [f.code for f in plan.flats if assignment[f.code] == box.code]
        order = _topo_order(
            members,
            constraints[box.code],
            fixed_stacks.get(box.code),
        )
        if order is None:
            return None, []
        result[box.code] = order
    return result, []


# ---------------------------------------------------------------------------
# 第三阶段：枚举未封箱景片的归属（容量/封箱排他剪枝 + 记忆化）
# ---------------------------------------------------------------------------

def _capacity_findings(
    plan: NormalizedPackingPlan,
    sealed_map: dict[str, str],
    capacities: dict[str, int],
    used_sealed: dict[str, int],
) -> list[str]:
    """枚举失败后给出容量视角的具体证据（可能为空；只列可直接证明的问题）。"""
    findings: list[str] = []
    free_flats = [f for f in plan.flats if f.code not in sealed_map]
    cap = {b.code: capacities[b.code] - used_sealed[b.code] for b in plan.boxes}

    # 单片：任何可用箱剩余容量都不够
    for f in free_flats:
        fitting = [b for b in f.allowed_boxes if cap[b] >= f.thickness]
        if not fitting:
            findings.append(
                f"景片 {f.code}（厚度 {f.thickness}）的可用箱子 "
                f"{list(f.allowed_boxes)} 剩余可叠厚度都不足"
            )

    # 整体：每个可用箱集合的总厚度超出其容量之和
    by_allowed: dict[tuple[str, ...], int] = {}
    for f in free_flats:
        key = tuple(sorted(f.allowed_boxes))
        by_allowed[key] = by_allowed.get(key, 0) + f.thickness
    for key, total in by_allowed.items():
        room = sum(cap[b] for b in key)
        if total > room:
            findings.append(
                f"只能装入 {list(key)} 的景片合计厚度 {total}，"
                f"超过这些箱子的剩余可叠厚度之和 {room}"
            )
    return findings


def solve_packing(
    plan: NormalizedPackingPlan,
    scene_map: dict[str, str] | None = None,
) -> PackingAnalysis:
    """试排主入口：返回完整分析（可行装法或矛盾原因）。"""
    scene_map = scene_map or {}
    analysis = PackingAnalysis(
        feasible=False, scene_map=dict(scene_map),
        checked_scene_codes=sorted({op.scene for op in plan.operations}),
    )

    # 换景编号校验（依据已保存口令表）
    known = set(scene_map)
    unknown = sorted({op.scene for op in plan.operations if op.scene not in known})
    analysis.unknown_scenes = unknown
    if unknown:
        analysis.reason = REASON_SCENE_UNKNOWN
        analysis.reason_desc = REASON_DESC[REASON_SCENE_UNKNOWN]
        analysis.details = [
            f"换景编号 {c!r} 不在已保存口令表的换景列表 {sorted(known)} 中"
            for c in unknown
        ]
        return analysis

    # 第一阶段：取还记录自相矛盾
    record_details, hard_conflicts = check_record_conflicts(plan)
    if record_details:
        analysis.reason = REASON_RECORD_CONFLICT
        analysis.reason_desc = REASON_DESC[REASON_RECORD_CONFLICT]
        analysis.details = record_details
        analysis.hard_conflicts = hard_conflicts
        return analysis

    capacities = {b.code: b.capacity for b in plan.boxes}
    thickness = {f.code: f.thickness for f in plan.flats}

    # 封箱：归属与开场顺序固定，封箱箱不再接收其他景片
    sealed_map: dict[str, str] = {}
    fixed_stacks: dict[str, list[str]] = {}
    used_sealed: dict[str, int] = {b.code: 0 for b in plan.boxes}
    sealed_box_codes: set[str] = set()
    for sb in plan.sealed_boxes:
        sealed_box_codes.add(sb.box)
        fixed_stacks[sb.box] = list(sb.sealed_flats)
        total = 0
        for fcode in sb.sealed_flats:
            sealed_map[fcode] = sb.box
            total += thickness[fcode]
        used_sealed[sb.box] = total
        if total > capacities[sb.box]:
            analysis.reason = REASON_CAPACITY
            analysis.reason_desc = REASON_DESC[REASON_CAPACITY]
            analysis.details = [
                f"封箱 {sb.box} 清单内景片合计厚度 {total} "
                f"超过该箱可叠总厚度 {capacities[sb.box]}，与封好的现状矛盾"
            ]
            return analysis

    assignment: dict[str, str] = dict(sealed_map)
    free_flats = [f for f in plan.flats if f.code not in sealed_map]

    # 静态剪枝：未封箱景片的可用箱不能是封箱箱，且至少有一个箱放得下
    static_problems: list[str] = []
    for f in free_flats:
        candidates = [b for b in f.allowed_boxes if b not in sealed_box_codes]
        if not candidates:
            static_problems.append(
                f"景片 {f.code} 的可用箱子 {list(f.allowed_boxes)} 都已封箱，"
                "封箱箱不能再装入清单外的景片"
            )
        elif not any(
            capacities[b] - used_sealed[b] >= f.thickness for b in candidates
        ):
            static_problems.append(
                f"景片 {f.code}（厚度 {f.thickness}）的可用箱子 "
                f"{candidates} 剩余可叠厚度都不足"
            )
    if static_problems:
        analysis.reason = REASON_CAPACITY
        analysis.reason_desc = REASON_DESC[REASON_CAPACITY]
        analysis.details = static_problems
        return analysis

    used = dict(used_sealed)
    memo: set[tuple[tuple[str, str], ...]] = set()
    found: dict[str, list[str]] | None = None
    # 搜索过程中收集到的硬冲突与“归属可行但顺序失败”证据（局部状态，成功即丢弃）。
    hard_conflict_seen: list[dict[str, Any]] = []
    order_failure_seen = False

    def dfs(idx: int) -> bool:
        nonlocal found, order_failure_seen
        if idx == len(free_flats):
            signature = tuple(sorted(assignment.items()))
            if signature in memo:
                return False
            memo.add(signature)
            stacks, conflicts = evaluate_assignment(
                plan, assignment, sealed_map, fixed_stacks
            )
            if stacks is None:
                if conflicts:
                    hard_conflict_seen.extend(conflicts)
                else:
                    order_failure_seen = True
                return False
            found = stacks
            return True

        flat = free_flats[idx]
        for box_code in flat.allowed_boxes:
            if box_code in sealed_box_codes:
                continue
            if used[box_code] + flat.thickness > capacities[box_code]:
                continue
            assignment[flat.code] = box_code
            used[box_code] += flat.thickness
            if dfs(idx + 1):
                return True
            used[box_code] -= flat.thickness
            del assignment[flat.code]
        return False

    dfs(0)

    if found is None:
        if hard_conflict_seen:
            # 硬冲突（还片挡住下次取片）：本质是顺序不可解。
            analysis.reason = REASON_ORDER_CONFLICT
            analysis.reason_desc = REASON_DESC[REASON_ORDER_CONFLICT]
            analysis.hard_conflicts = hard_conflict_seen
            analysis.details = [c["message"] for c in hard_conflict_seen]
            return analysis
        if order_failure_seen:
            analysis.reason = REASON_ORDER_CONFLICT
            analysis.reason_desc = REASON_DESC[REASON_ORDER_CONFLICT]
            findings = _capacity_findings(plan, sealed_map, capacities, used_sealed)
            analysis.details = findings + [
                "容量可行的归属组合均无法同时满足全部取片的箱顶顺序约束"
                "（开场叠放次序存在互斥要求）"
            ]
            return analysis
        analysis.reason = REASON_CAPACITY
        analysis.reason_desc = REASON_DESC[REASON_CAPACITY]
        findings = _capacity_findings(plan, sealed_map, capacities, used_sealed)
        analysis.details = findings or [
            "在可用箱子与可叠总厚度限制下，不存在能放下全部景片的归属组合"
        ]
        return analysis

    # ---- 可行：组装报告 ----
    analysis.feasible = True
    analysis.assignments = dict(assignment)
    box_by_name = {b.code: b for b in plan.boxes}
    for box in plan.boxes:
        stack = found[box.code]
        used_thickness = sum(thickness[c] for c in stack)
        analysis.boxes.append(
            BoxResult(
                box=box.code,
                box_name=box.name,
                sealed=box.code in sealed_box_codes,
                capacity=box.capacity,
                used_thickness=used_thickness,
                opening_stack=stack,
            )
        )
    for op in plan.operations:
        analysis.operations.append(
            OperationResult(
                index=op.index,
                scene=op.scene,
                scene_name=scene_map.get(op.scene, ""),
                action=op.action,
                flat=op.flat,
                box=assignment[op.flat],
            )
        )
    return analysis


def simulate_plan(
    plan: NormalizedPackingPlan, assignment: dict[str, str], stacks: dict[str, list[str]]
) -> list[dict[str, Any]]:
    """独立复核：按开场清单与归属逐步模拟取还，返回每一步后的箱顶快照。

    任何一步违反箱顶/在箱规则即抛出 AssertionError（供测试与自检使用）。
    """
    stacks = {b: list(s) for b, s in stacks.items()}
    outside: set[str] = set()
    trace: list[dict[str, Any]] = []
    for op in plan.operations:
        box = assignment[op.flat]
        if op.action == FETCH:
            assert op.flat not in outside, f"第{op.index}步取了箱外景片 {op.flat}"
            assert stacks[box], f"第{op.index}步箱 {box} 已空"
            top = stacks[box].pop(0)
            assert top == op.flat, (
                f"第{op.index}步箱顶是 {top} 而非要取的 {op.flat}"
            )
            outside.add(op.flat)
        else:
            assert op.flat in outside, f"第{op.index}步还了箱内景片 {op.flat}"
            stacks[box].insert(0, op.flat)
            outside.discard(op.flat)
        trace.append({
            "index": op.index,
            "action": op.action,
            "flat": op.flat,
            "box": box,
            "stack_top_to_bottom": list(stacks[box]),
        })
    assert not outside, f"散场未归箱：{sorted(outside)}"
    return trace
