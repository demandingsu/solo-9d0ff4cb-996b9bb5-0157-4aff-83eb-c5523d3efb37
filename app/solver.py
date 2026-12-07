"""整数秒口令排法的约束求解与“露景”判定。

建模
----
所有约束都是差分约束 ``t[v] >= t[u] + w``，在图中表现为一条有向边
``u -> v``，权为 ``w``：

* 时间窗 ``earliest <= t_i <= latest``：引入锚点节点 ``Z``（代表 0 秒基准），
  加边 ``Z -> i`` 权 ``earliest`` 与 ``i -> Z`` 权 ``-latest``。
* 两条口令的先后与最小间隔：``t[after] - t[before] >= min_interval``，
  即边 ``before -> after`` 权 ``min_interval``。
* 换景硬性次序（整数秒）：开工严格早于收工 => ``t[finish] - t[start] >= 1``；
  熄灯严格早于亮灯 => ``t[lights_on] - t[lights_out] >= 1``。

可行性判定
----------
对 ``x[v] >= x[u] + w`` 做最长路 Bellman-Ford：若存在正环则无解；
否则收敛后的距离就是一组整数解（再整体减去锚点距离，令锚点归零，
时间窗仍成立）。

露景判定
--------
换景留在暗场内的边界条件（题目允许同秒对齐）是
``t[start] >= t[lights_out]`` 且 ``t[finish] <= t[lights_on]``。
因此“存在合法排法会露景”等价于以下两个违规分支之一在基础约束下仍可行：

* 开工早于熄灯：``t[lights_out] - t[start] >= 1``（加边 start -> lights_out, 1）；
* 收工晚于亮灯：``t[finish] - t[lights_on] >= 1``（加边 lights_on -> finish, 1）。

领单要求“所有合法排法都让换景留在暗场”，即两个违规分支对每个换景都不可行。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .schemas import NormalizedSheet

ZERO_NODE = "__ZERO__"

VIOLATION_START_BEFORE_OFF = "start_before_lights_out"
VIOLATION_FINISH_AFTER_ON = "finish_after_lights_on"

VIOLATION_DESC = {
    VIOLATION_START_BEFORE_OFF: "开工时刻早于熄灯时刻——换景开工时灯光尚未熄灭，会露景",
    VIOLATION_FINISH_AFTER_ON: "收工时刻晚于亮灯时刻——换景收工时灯光已经亮起，会露景",
}


@dataclass
class CycleInfo:
    node_indices: list[int] = field(default_factory=list)
    edges: list[dict[str, int]] = field(default_factory=list)


def longest_path_solve(
    n: int, edges: list[tuple[int, int, int]]
) -> tuple[list[int] | None, CycleInfo | None]:
    """求解差分约束系统。

    返回 ``(dist, cycle)``：
      * 收敛时 ``dist`` 为一组满足全部 ``dist[v] >= dist[u] + w`` 的整数距离；
      * 检测到正环时返回 ``(None, CycleInfo)``。
    所有节点初始距离为 0，等价于从虚拟源向每个节点连一条权 0 的边。
    """
    dist = [0] * n
    pred: list[tuple[int, int] | None] = [None] * n
    last_changed = -1
    changed = False

    # 最多 n 轮松弛：n-1 轮足以传播任意简单路径，第 n 轮仍在更新即正环。
    for _ in range(n):
        changed = False
        for u, v, w in edges:
            nd = dist[u] + w
            if nd > dist[v]:
                dist[v] = nd
                pred[v] = (u, w)
                changed = True
                last_changed = v
        if not changed:
            break

    if not changed:
        return dist, None
    return None, _extract_cycle(pred, last_changed)


def _extract_cycle(pred: list[tuple[int, int] | None], start: int) -> CycleInfo:
    """沿前驱指针从最后更新的节点回溯，提取正环上的节点与边。"""
    order: list[int] = []
    position: dict[int, int] = {}
    cur = start
    while cur is not None and cur not in position:
        position[cur] = len(order)
        order.append(cur)
        parent = pred[cur]
        cur = parent[0] if parent is not None else None

    if cur is not None and cur in position:
        cycle_nodes = order[position[cur]:]
    else:
        cycle_nodes = order

    cycle_edges: list[dict[str, int]] = []
    for v in cycle_nodes:
        parent = pred[v]
        if parent is not None:
            u, w = parent
            cycle_edges.append({"from_index": u, "to_index": v, "weight": w})
    return CycleInfo(node_indices=cycle_nodes, edges=cycle_edges)


def build_graph(
    sheet: "NormalizedSheet",
) -> tuple[list[tuple[int, int, int]], dict[str, int], list[str], int]:
    """构造基础约束图，返回 (边, 口令code->节点下标, 节点标签, 锚点下标)。"""
    labels = [cue.code for cue in sheet.cues] + [ZERO_NODE]
    index = {code: i for i, code in enumerate(cue.code for cue in sheet.cues)}
    zero = len(sheet.cues)

    edges: list[tuple[int, int, int]] = []

    # 时间窗（绝对整数秒），借锚点 Z 固定 0 秒基准的相对关系。
    for cue in sheet.cues:
        i = index[cue.code]
        edges.append((zero, i, int(cue.earliest)))   # t_i >= 0 + earliest
        edges.append((i, zero, -int(cue.latest)))    # 0 >= t_i - latest

    # 两条口令的先后与最小间隔。
    for constraint in sheet.constraints:
        edges.append(
            (
                index[constraint.before],
                index[constraint.after],
                int(constraint.min_interval),
            )
        )

    # 换景硬性次序：严格早于 => 整数秒差至少 1。
    for scene in sheet.scene_changes:
        edges.append((index[scene.start], index[scene.finish], 1))
        edges.append((index[scene.lights_out], index[scene.lights_on], 1))

    return edges, index, labels, zero


def normalize_assignment(
    dist: list[int], zero: int, labels: list[str]
) -> dict[str, int]:
    """把解整体平移，令锚点 Z 的时刻为 0，得到每条口令的整数秒时刻。"""
    gauge = int(dist[zero])
    return {
        labels[i]: int(dist[i] - gauge)
        for i in range(len(labels))
        if i != zero
    }


def validate_assignment(
    assignment: dict[str, int], sheet: "NormalizedSheet"
) -> str | None:
    """对解做一次独立复核，返回第一条违反说明；全部满足返回 None。"""
    cues = {cue.code: cue for cue in sheet.cues}
    for code, moment in assignment.items():
        cue = cues.get(code)
        if cue is None:
            return f"排法中出现未知口令 {code!r}"
        if not (int(cue.earliest) <= moment <= int(cue.latest)):
            return (
                f"口令 {code} 时刻 {moment} 秒超出允许窗口 "
                f"[{cue.earliest}, {cue.latest}]"
            )

    for constraint in sheet.constraints:
        gap = assignment[constraint.after] - assignment[constraint.before]
        if gap < int(constraint.min_interval):
            return (
                f"口令约束 {constraint.before} → {constraint.after} 要求最小间隔 "
                f"{constraint.min_interval} 秒，实际仅 {gap} 秒"
            )

    for scene in sheet.scene_changes:
        if assignment[scene.start] >= assignment[scene.finish]:
            return f"换景 {scene.code} 不满足开工严格早于收工"
        if assignment[scene.lights_out] >= assignment[scene.lights_on]:
            return f"换景 {scene.code} 不满足熄灯严格早于亮灯"

    return None


@dataclass
class SceneReport:
    code: str
    name: str
    start: str
    finish: str
    lights_out: str
    lights_on: str
    exposed: bool
    violation: str | None
    violation_desc: str | None
    branch_start_before_off: bool
    branch_finish_after_on: bool
    witness: dict[str, int] | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "name": self.name,
            "cues": {
                "start_work": self.start,
                "finish_work": self.finish,
                "lights_out": self.lights_out,
                "lights_on": self.lights_on,
            },
            "exposed": self.exposed,
            "violation": self.violation,
            "violation_desc": self.violation_desc,
            "branch_start_before_lights_out_feasible": self.branch_start_before_off,
            "branch_finish_after_lights_on_feasible": self.branch_finish_after_on,
            "witness_schedule": self.witness,
        }


@dataclass
class Analysis:
    solvable: bool
    conflict: dict[str, Any] | None = None
    schedule: dict[str, int] | None = None
    dark_schedule: dict[str, int] | None = None
    scenes: list[SceneReport] = field(default_factory=list)

    @property
    def exposures(self) -> list[SceneReport]:
        return [scene for scene in self.scenes if scene.exposed]

    @property
    def all_dark(self) -> bool:
        """所有合法排法是否都让全部换景留在暗场内。"""
        return self.solvable and not self.exposures

    def to_report(self) -> dict[str, Any]:
        return {
            "solvable": self.solvable,
            "all_dark": self.all_dark,
            "conflict": self.conflict,
            "schedule": self.schedule,
            "dark_schedule": self.dark_schedule,
            "scene_count": len(self.scenes),
            "exposure_count": len(self.exposures),
            "exposures": [scene.to_dict() for scene in self.exposures],
            "scenes": [scene.to_dict() for scene in self.scenes],
        }


def _conflict_to_dict(cycle: CycleInfo, labels: list[str]) -> dict[str, Any]:
    cycle_edges = [
        {
            "from": labels[e["from_index"]],
            "to": labels[e["to_index"]],
            "weight": e["weight"],
        }
        for e in cycle.edges
        if 0 <= e["from_index"] < len(labels) and 0 <= e["to_index"] < len(labels)
    ]
    cycle_nodes = [
        labels[i] for i in cycle.node_indices if 0 <= i < len(labels)
    ]
    return {
        "type": "positive_cycle",
        "message": (
            "时间窗、口令先后/最小间隔与换景次序约束互相矛盾，"
            "不存在任何合法整数秒排法（差分约束检测到正环）。"
        ),
        "cycle_nodes": cycle_nodes,
        "cycle_edges": cycle_edges,
    }


def _solve_with_extra(
    base_edges: list[tuple[int, int, int]],
    n: int,
    labels: list[str],
    zero: int,
    extra_edges: list[tuple[int, int, int]],
    sheet: "NormalizedSheet",
) -> tuple[dict[str, int] | None, CycleInfo | None]:
    dist, cycle = longest_path_solve(n, base_edges + extra_edges)
    if dist is None:
        return None, cycle
    assignment = normalize_assignment(dist, zero, labels)
    problem = validate_assignment(assignment, sheet)
    if problem is not None:  # 理论上不应发生；防御性处理
        raise RuntimeError(f"求解器返回的排法未通过复核：{problem}")
    return assignment, None


def analyze(sheet: "NormalizedSheet") -> Analysis:
    """对一份口令表做完整核查：基础可行性 + 每个换景的露景存在性。"""
    base_edges, index, labels, zero = build_graph(sheet)
    n = len(labels)

    dist, cycle = longest_path_solve(n, base_edges)
    if dist is None:
        return Analysis(
            solvable=False,
            conflict=_conflict_to_dict(cycle, labels) if cycle else None,
        )

    schedule = normalize_assignment(dist, zero, labels)
    problem = validate_assignment(schedule, sheet)
    if problem is not None:
        raise RuntimeError(f"求解器返回的基础排法未通过复核：{problem}")

    # 额外求一组“所有换景都满足暗场包含”的排法（仅供修订参考）。
    # 暗场包含：t[start] >= t[lights_out]  => 边 lights_out -> start 权 0；
    #           t[finish] <= t[lights_on]   => 边 finish -> lights_on 权 0。
    dark_edges: list[tuple[int, int, int]] = list(base_edges)
    for scene in sheet.scene_changes:
        dark_edges.append((index[scene.lights_out], index[scene.start], 0))
        dark_edges.append((index[scene.finish], index[scene.lights_on], 0))
    dark_dist, dark_cycle = longest_path_solve(n, dark_edges)
    dark_schedule = (
        normalize_assignment(dark_dist, zero, labels)
        if dark_dist is not None
        else None
    )
    if dark_schedule is not None:
        if validate_assignment(dark_schedule, sheet) is not None:
            dark_schedule = None
        else:
            for scene in sheet.scene_changes:
                if not (
                    dark_schedule[scene.start] >= dark_schedule[scene.lights_out]
                    and dark_schedule[scene.finish] <= dark_schedule[scene.lights_on]
                ):
                    dark_schedule = None
                    break

    scene_reports: list[SceneReport] = []
    for scene in sheet.scene_changes:
        start_i = index[scene.start]
        finish_i = index[scene.finish]
        off_i = index[scene.lights_out]
        on_i = index[scene.lights_on]

        # 分支 A：开工严格早于熄灯（整数秒 => 至少早 1 秒）。
        witness_a, _ = _solve_with_extra(
            base_edges,
            n,
            labels,
            zero,
            [(start_i, off_i, 1)],
            sheet,
        )
        # 分支 B：收工严格晚于亮灯。
        witness_b, _ = _solve_with_extra(
            base_edges,
            n,
            labels,
            zero,
            [(on_i, finish_i, 1)],
            sheet,
        )

        branch_a = witness_a is not None
        branch_b = witness_b is not None
        exposed = branch_a or branch_b

        if branch_a:
            violation = VIOLATION_START_BEFORE_OFF
            witness = witness_a
        elif branch_b:
            violation = VIOLATION_FINISH_AFTER_ON
            witness = witness_b
        else:
            violation = None
            witness = None

        scene_reports.append(
            SceneReport(
                code=scene.code,
                name=scene.name,
                start=scene.start,
                finish=scene.finish,
                lights_out=scene.lights_out,
                lights_on=scene.lights_on,
                exposed=exposed,
                violation=violation,
                violation_desc=VIOLATION_DESC.get(violation) if violation else None,
                branch_start_before_off=branch_a,
                branch_finish_after_on=branch_b,
                witness=witness,
            )
        )

    return Analysis(
        solvable=True,
        schedule=schedule,
        dark_schedule=dark_schedule,
        scenes=scene_reports,
    )
