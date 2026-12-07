"""装箱试排接口的数据模型与规范化。

入站 JSON 兼容中英文字段别名，规范化后内部统一使用
``code / thickness / allowed_boxes``、``code / capacity``、
``code / sealed_flats``、``scene / index / action / flat`` 这套 canonical 字段。

业务口径见 app/packing_solver.py 模块文档。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import AliasChoices, BaseModel, ConfigDict, Field


class PackingStructureError(ValueError):
    """试排请求结构非法（编号重复、引用缺失等），对应 HTTP 422。"""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))


def _aliases(*names: str) -> AliasChoices:
    return AliasChoices(*names)


FETCH = "fetch"
RETURN = "return"

_ACTION_ALIASES = {
    "fetch": FETCH,
    "take": FETCH,
    "pick": FETCH,
    "pickup": FETCH,
    "out": FETCH,
    "取": FETCH,
    "取片": FETCH,
    "取走": FETCH,
    "取出": FETCH,
    "拿": FETCH,
    "return": RETURN,
    "put": RETURN,
    "putback": RETURN,
    "back": RETURN,
    "in": RETURN,
    "还": RETURN,
    "还回": RETURN,
    "还片": RETURN,
    "放回": RETURN,
    "叠回": RETURN,
}


def normalize_action(raw: str) -> str | None:
    if raw is None:
        return None
    key = str(raw).strip().lower().replace("_", "").replace("-", "").replace(" ", "")
    if key in _ACTION_ALIASES:
        return _ACTION_ALIASES[key]
    return None


class FlatIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    code: str = Field(
        min_length=1,
        max_length=64,
        validation_alias=_aliases(
            "code", "id", "flat_code", "key", "景片编号", "景片", "编号", "片号",
        ),
        description="景片唯一编号，如 P1",
    )
    name: str = Field(
        default="",
        validation_alias=_aliases("name", "label", "title", "flat_name", "景片名称", "名称"),
        description="景片名称（可选）",
    )
    thickness: int = Field(
        ge=1,
        validation_alias=_aliases(
            "thickness", "thick", "depth", "size", "厚度", "厚度值",
        ),
        description="景片厚度（正整数；与箱子可叠总厚度同一计量单位）",
    )
    allowed_boxes: list[str] = Field(
        min_length=1,
        validation_alias=_aliases(
            "allowed_boxes", "allowed_box", "boxes", "box_codes", "eligible_boxes",
            "可用箱子", "可装箱", "允许箱子", "适用箱子",
        ),
        description="该景片允许装入的箱子编号列表（至少 1 个）",
    )


class BoxIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    code: str = Field(
        min_length=1,
        max_length=64,
        validation_alias=_aliases(
            "code", "id", "box_code", "key", "箱子编号", "箱子", "编号", "箱号",
        ),
        description="箱子唯一编号，如 B1",
    )
    name: str = Field(
        default="",
        validation_alias=_aliases("name", "label", "title", "box_name", "箱子名称", "名称"),
        description="箱子名称（可选）",
    )
    capacity: int = Field(
        ge=1,
        validation_alias=_aliases(
            "capacity", "max_thickness", "limit", "stack_capacity", "max_total_thickness",
            "可叠总厚度", "容量", "总厚度上限", "厚度上限",
        ),
        description="箱子可叠总厚度上限（正整数）",
    )


class SealedBoxIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    box: str = Field(
        min_length=1,
        validation_alias=_aliases(
            "box", "box_code", "code", "id", "箱子编号", "箱子", "箱号", "编号",
        ),
        description="已封好的箱子编号",
    )
    sealed_flats: list[str] = Field(
        min_length=1,
        validation_alias=_aliases(
            "sealed_flats", "flats", "stack", "contents", "flat_codes", "stack_top_to_bottom",
            "封箱清单", "清单", "从顶到底", "顶到底清单", "景片清单",
        ),
        description="封箱时该箱从箱顶到箱底的景片编号清单（顺序即开场顺序，整箱保留）",
    )


class PackingOperationIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    scene: str = Field(
        min_length=1,
        validation_alias=_aliases(
            "scene", "scene_code", "scene_change", "scene_change_code", "change", "cue",
            "换景编号", "换景", "场景编号",
        ),
        description="所属换景编号（须能在已保存口令表的换景中找到）",
    )
    action: str = Field(
        min_length=1,
        validation_alias=_aliases(
            "action", "op", "operation", "type", "动作", "操作", "取还",
        ),
        description="取或还：fetch/取（从箱顶取）、return/还（叠回原箱顶）",
    )
    flat: str = Field(
        min_length=1,
        validation_alias=_aliases(
            "flat", "flat_code", "code", "id", "景片编号", "景片", "片号",
        ),
        description="被取/还的景片编号",
    )


class PackingPlanIn(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        extra="ignore",
        json_schema_extra={
            "example": {
                "title": "《夜林奇遇》巡演装箱试排（可行示例）",
                "revision_number": 1,
                "flats": [
                    {"code": "P1", "name": "森林·左片", "thickness": 3, "allowed_boxes": ["B1", "B2"]},
                    {"code": "P2", "name": "森林·右片", "thickness": 5, "allowed_boxes": ["B1"]},
                    {"code": "P3", "name": "树桩片", "thickness": 2, "allowed_boxes": ["B1", "B2"]},
                    {"code": "P4", "name": "木偶台底片", "thickness": 4, "allowed_boxes": ["B2", "B3"]},
                    {"code": "P5", "name": "木偶台背片", "thickness": 4, "allowed_boxes": ["B3"]},
                    {"code": "P6", "name": "夜空片", "thickness": 6, "allowed_boxes": ["B2", "B3"]}
                ],
                "boxes": [
                    {"code": "B1", "name": "一号箱", "capacity": 12},
                    {"code": "B2", "name": "二号箱", "capacity": 10},
                    {"code": "B3", "name": "三号箱", "capacity": 12}
                ],
                "sealed_boxes": [],
                "operations": [
                    {"scene": "SC1", "action": "fetch", "flat": "P1"},
                    {"scene": "SC1", "action": "return", "flat": "P1"},
                    {"scene": "SC2", "action": "fetch", "flat": "P4"},
                    {"scene": "SC2", "action": "fetch", "flat": "P5"},
                    {"scene": "SC2", "action": "return", "flat": "P5"},
                    {"scene": "SC2", "action": "return", "flat": "P4"}
                ]
            }
        },
    )

    title: str = Field(
        default="",
        validation_alias=_aliases("title", "name", "plan_title", "试排名称", "标题"),
        description="试排标题（可选）",
    )
    revision_number: int | None = Field(
        default=None,
        validation_alias=_aliases(
            "revision_number", "revision", "number", "sheet_number", "cue_sheet_number",
            "口令表编号", "编号", "修订编号",
        ),
        description="依据的已保存口令表编号；省略则使用当前生效编号（换景编号按它校验）",
    )
    flats: list[FlatIn] = Field(
        min_length=1,
        max_length=12,
        validation_alias=_aliases("flats", "flat_list", "sheets", "景片", "景片列表"),
        description="至多 12 片薄景片；每片填厚度与可用箱子",
    )
    boxes: list[BoxIn] = Field(
        min_length=2,
        max_length=3,
        validation_alias=_aliases("boxes", "box_list", "trunks", "箱子", "箱子列表"),
        description="2～3 只箱子；每只填可叠总厚度上限",
    )
    sealed_boxes: list[SealedBoxIn] = Field(
        default_factory=list,
        validation_alias=_aliases(
            "sealed_boxes", "sealed", "locked_boxes", "封箱", "已封箱", "封好的箱子",
        ),
        description="已封好的箱子（可选）：提交从顶到底的清单，保留这箱的开场装法",
    )
    operations: list[PackingOperationIn] = Field(
        min_length=1,
        validation_alias=_aliases(
            "operations", "operation", "ops", "sequence", "flow",
            "取还顺序", "取还记录", "取还序列", "换景顺序", "操作序列",
        ),
        description="整场取还顺序（按已保存口令表的换景编号录入）",
    )


@dataclass(frozen=True)
class Flat:
    code: str
    name: str
    thickness: int
    allowed_boxes: tuple[str, ...]


@dataclass(frozen=True)
class Box:
    code: str
    name: str
    capacity: int


@dataclass(frozen=True)
class SealedBox:
    box: str
    sealed_flats: tuple[str, ...]


@dataclass(frozen=True)
class PackingOperation:
    index: int
    scene: str
    action: str  # fetch / return
    flat: str


@dataclass
class NormalizedPackingPlan:
    title: str
    revision_number: int | None
    flats: list[Flat]
    boxes: list[Box]
    sealed_boxes: list[SealedBox]
    operations: list[PackingOperation] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "revision_number": self.revision_number,
            "flats": [
                {
                    "code": f.code,
                    "name": f.name,
                    "thickness": f.thickness,
                    "allowed_boxes": list(f.allowed_boxes),
                }
                for f in self.flats
            ],
            "boxes": [
                {"code": b.code, "name": b.name, "capacity": b.capacity}
                for b in self.boxes
            ],
            "sealed_boxes": [
                {"box": s.box, "sealed_flats": list(s.sealed_flats)}
                for s in self.sealed_boxes
            ],
            "operations": [
                {
                    "index": op.index,
                    "scene": op.scene,
                    "action": op.action,
                    "flat": op.flat,
                }
                for op in self.operations
            ],
        }


def normalize_packing_plan(plan_in: PackingPlanIn) -> NormalizedPackingPlan:
    """规范化试排请求，并做编号/引用/封箱清单等结构完整性检查。"""
    errors: list[str] = []

    # ---- 景片 ----
    flats: list[Flat] = []
    seen_flats: set[str] = set()
    for raw in plan_in.flats:
        code = raw.code.strip()
        if code in seen_flats:
            errors.append(f"景片编号重复：{code}")
            continue
        seen_flats.add(code)
        allowed: list[str] = []
        seen_boxes_for_flat: set[str] = set()
        for b in (raw.allowed_boxes or []):
            bc = (b or "").strip()
            if not bc:
                continue
            if bc not in seen_boxes_for_flat:
                seen_boxes_for_flat.add(bc)
                allowed.append(bc)
        if not allowed:
            errors.append(f"景片 {code} 没有填写任何可用箱子")
        flats.append(
            Flat(
                code=code,
                name=(raw.name or "").strip(),
                thickness=int(raw.thickness),
                allowed_boxes=tuple(allowed),
            )
        )

    # ---- 箱子 ----
    boxes: list[Box] = []
    seen_boxes: set[str] = set()
    for raw in plan_in.boxes:
        code = raw.code.strip()
        if code in seen_boxes:
            errors.append(f"箱子编号重复：{code}")
            continue
        seen_boxes.add(code)
        boxes.append(
            Box(code=code, name=(raw.name or "").strip(), capacity=int(raw.capacity))
        )

    # 景片可用箱子必须存在
    for flat in flats:
        for bc in flat.allowed_boxes:
            if bc not in seen_boxes:
                errors.append(
                    f"景片 {flat.code} 的可用箱子 {bc!r} 不在箱子列表中"
                )

    # ---- 取还记录 ----
    operations: list[PackingOperation] = []
    for i, raw in enumerate(plan_in.operations, start=1):
        scene = raw.scene.strip()
        flat = raw.flat.strip()
        action = normalize_action(raw.action)
        if action is None:
            errors.append(
                f"第 {i} 条取还记录的动作 {raw.action!r} 无法识别，"
                "应为 fetch/取 或 return/还"
            )
            action = "unknown"
        if flat not in seen_flats:
            errors.append(f"第 {i} 条取还记录的景片 {flat!r} 不在景片列表中")
        operations.append(PackingOperation(index=i, scene=scene, action=action, flat=flat))

    # ---- 封箱 ----
    sealed: list[SealedBox] = []
    seen_sealed: set[str] = set()
    for raw in plan_in.sealed_boxes:
        box_code = raw.box.strip()
        if box_code not in seen_boxes:
            errors.append(f"封箱记录的箱子 {box_code!r} 不在箱子列表中")
            continue
        if box_code in seen_sealed:
            errors.append(f"箱子 {box_code} 提交了多份封箱清单，每只箱至多一份")
            continue
        seen_sealed.add(box_code)
        stack: list[str] = []
        stack_seen: set[str] = set()
        for fc in raw.sealed_flats:
            fcode = (fc or "").strip()
            if not fcode:
                continue
            if fcode not in seen_flats:
                errors.append(f"箱子 {box_code} 封箱清单中的景片 {fcode!r} 不在景片列表中")
                continue
            if fcode in stack_seen:
                errors.append(f"箱子 {box_code} 封箱清单中景片 {fcode} 重复出现")
                continue
            stack_seen.add(fcode)
            stack.append(fcode)
        if not stack:
            errors.append(f"箱子 {box_code} 的封箱清单为空，封箱至少要含 1 片景片")
            continue
        sealed.append(SealedBox(box=box_code, sealed_flats=tuple(stack)))

    # 同一景片不能被封进两只箱
    sealed_owner: dict[str, str] = {}
    for s in sealed:
        for fcode in s.sealed_flats:
            if fcode in sealed_owner:
                errors.append(
                    f"景片 {fcode} 同时出现在箱子 {sealed_owner[fcode]} 与 {s.box} "
                    "的封箱清单中，一片景片只能封入一只箱"
                )
            else:
                sealed_owner[fcode] = s.box
        # 封入的景片必须允许使用这只箱
        for fcode in s.sealed_flats:
            flat = next((f for f in flats if f.code == fcode), None)
            if flat is not None and s.box not in flat.allowed_boxes:
                errors.append(
                    f"景片 {fcode} 的可用箱子不含 {s.box}，不能封入该箱"
                )

    if errors:
        raise PackingStructureError(errors)

    return NormalizedPackingPlan(
        title=(plan_in.title or "").strip(),
        revision_number=plan_in.revision_number,
        flats=flats,
        boxes=boxes,
        sealed_boxes=sealed,
        operations=operations,
    )
