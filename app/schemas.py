"""API 数据模型与口令表规范化。

入站 JSON 兼容常见字段名（含中文键），规范化后内部一律使用
``code / before / after / min_interval / start / finish / lights_out / lights_on``
这套canonical 字段，并以 canonical JSON 存入 SQLite。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from pydantic import AliasChoices, BaseModel, ConfigDict, Field


class SheetStructureError(ValueError):
    """口令表结构非法（引用缺失、编号重复等），对应 HTTP 422。"""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))


def _aliases(*names: str) -> AliasChoices:
    return AliasChoices(*names)


class CueIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    code: str = Field(
        min_length=1,
        max_length=64,
        validation_alias=_aliases("code", "id", "cue", "cue_code", "口令", "口令编号"),
        description="口令唯一编号，如 S1、LO1",
    )
    name: str = Field(
        default="",
        validation_alias=_aliases("name", "label", "title", "cue_name", "口令名称", "名称"),
        description="口令名称，如“换景一·熄灯”",
    )
    earliest: int = Field(
        validation_alias=_aliases(
            "earliest", "earliest_second", "earliest_sec", "earliest_at",
            "min_second", "min", "earliest_time", "最早", "最早秒", "最早时刻",
        ),
        description="允许执行的最早整数秒（相对演出时间轴）",
    )
    latest: int = Field(
        validation_alias=_aliases(
            "latest", "latest_second", "latest_sec", "latest_at",
            "max_second", "max", "latest_time", "最晚", "最晚秒", "最晚时刻",
        ),
        description="允许执行的最晚整数秒（相对演出时间轴）",
    )


class ConstraintIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    before: str = Field(
        min_length=1,
        validation_alias=_aliases(
            "before", "before_code", "from", "from_code", "from_cue",
            "predecessor", "first", "先口令", "在前口令", "在先",
        ),
        description="先执行的口令编号",
    )
    after: str = Field(
        min_length=1,
        validation_alias=_aliases(
            "after", "after_code", "to", "to_code", "to_cue",
            "successor", "second", "后口令", "在后口令", "在后",
        ),
        description="后执行的口令编号",
    )
    min_interval: int = Field(
        default=0,
        ge=0,
        validation_alias=_aliases(
            "min_interval", "min_interval_seconds", "min_gap", "interval",
            "gap", "minimum_interval", "min_seconds", "最小间隔", "间隔秒", "最小间隔秒",
        ),
        description="两条口令之间的最小间隔（整数秒）：t[after] - t[before] >= 该值；"
        "0 表示允许同秒，要求严格先后请填 >=1 或置 strict=true",
    )
    strict: bool = Field(
        default=False,
        validation_alias=_aliases("strict", "strict_order", "strict_precedence", "严格先后"),
        description="是否要求严格先后；为 true 时等效最小间隔再 +1 秒",
    )


class SceneChangeIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    code: str = Field(
        min_length=1,
        max_length=64,
        validation_alias=_aliases("code", "id", "scene_code", "key", "scene_id", "换景编号", "编号"),
        description="换景唯一编号，如 SC1",
    )
    name: str = Field(
        default="",
        validation_alias=_aliases("name", "title", "scene_name", "label", "换景名称"),
        description="换景名称，如“换景一：台口森林布景”",
    )
    start: str = Field(
        min_length=1,
        validation_alias=_aliases(
            "start", "start_code", "start_cue", "work_start", "start_work",
            "开工", "开工口令", "开工口令编号",
        ),
        description="开工口令编号（严格早于收工口令）",
    )
    finish: str = Field(
        min_length=1,
        validation_alias=_aliases(
            "finish", "finish_code", "finish_cue", "work_finish", "end", "end_code",
            "收工", "收工口令", "收工口令编号",
        ),
        description="收工口令编号（严格晚于开工口令；可与亮灯同秒）",
    )
    lights_out: str = Field(
        min_length=1,
        validation_alias=_aliases(
            "lights_out", "lights_out_code", "lights_off", "light_off",
            "out", "off", "熄灯", "熄灯口令", "熄灯口令编号",
        ),
        description="熄灯口令编号（严格早于亮灯口令；可与开工同秒）",
    )
    lights_on: str = Field(
        min_length=1,
        validation_alias=_aliases(
            "lights_on", "lights_on_code", "light_on", "on",
            "亮灯", "亮灯口令", "亮灯口令编号",
        ),
        description="亮灯口令编号（严格晚于熄灯口令；可与收工同秒）",
    )


class SheetIn(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        extra="ignore",
        json_schema_extra={
            "example": {
                "title": "木偶戏口令表（示例：换景一存在露景排法）",
                "cues": [
                    {"code": "S1", "name": "换景一·开工", "earliest": 60, "latest": 90},
                    {"code": "LO1", "name": "换景一·熄灯", "earliest": 80, "latest": 100},
                    {"code": "LF1", "name": "换景一·收工", "earliest": 100, "latest": 130},
                    {"code": "ON1", "name": "换景一·亮灯", "earliest": 120, "latest": 140}
                ],
                "constraints": [],
                "scene_changes": [
                    {"code": "SC1", "name": "换景一", "start": "S1", "finish": "LF1",
                     "lights_out": "LO1", "lights_on": "ON1"}
                ]
            }
        },
    )

    title: str = Field(
        default="",
        validation_alias=_aliases("title", "name", "sheet_title", "table_title", "cue_sheet_title", "口令表名称", "标题"),
        description="口令表标题",
    )
    cues: list[CueIn] = Field(
        min_length=1,
        validation_alias=_aliases("cues", "cue_list", "cue_table", "口令", "口令列表", "口令表"),
        description="全部口令；每条必须给出最早/最晚整数秒",
    )
    constraints: list[ConstraintIn] = Field(
        default_factory=list,
        validation_alias=_aliases("constraints", "constraint", "pairs", "relations", "pair_constraints", "约束", "先后约束", "口令约束"),
        description="两条口令的先后与最小间隔约束（可选）",
    )
    scene_changes: list[SceneChangeIn] = Field(
        default_factory=list,
        validation_alias=_aliases(
            "scene_changes", "scenes", "changes", "scene_change", "scene_change_list",
            "换景", "换景列表", "换景口令",
        ),
        description="每次换景指定的开工/收工/熄灯/亮灯口令（可选）",
    )


class ClaimIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    number: int | None = Field(
        default=None,
        validation_alias=_aliases("number", "revision_number", "revision", "current_number", "sheet_number", "编号", "当前编号"),
        description="要领取的口令表编号（修订号）；POST /api/claim 请求体必填；"
        "走 /api/revisions/{number}/claim 路径时由路径参数提供，可省略",
    )
    claimant: str = Field(
        default="舞监",
        validation_alias=_aliases("claimant", "claimed_by", "claimer", "operator", "领单人", "领单者", "领取人"),
        description="领单人（可选，默认“舞监”）",
    )


@dataclass(frozen=True)
class Cue:
    code: str
    name: str
    earliest: int
    latest: int


@dataclass(frozen=True)
class PairConstraint:
    before: str
    after: str
    min_interval: int


@dataclass(frozen=True)
class SceneChange:
    code: str
    name: str
    start: str
    finish: str
    lights_out: str
    lights_on: str


@dataclass(frozen=True)
class NormalizedSheet:
    title: str
    cues: list[Cue]
    constraints: list[PairConstraint]
    scene_changes: list[SceneChange]

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "cues": [asdict(c) for c in self.cues],
            "constraints": [asdict(c) for c in self.constraints],
            "scene_changes": [asdict(s) for s in self.scene_changes],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "NormalizedSheet":
        return cls(
            title=data.get("title", "") or "",
            cues=[Cue(**c) for c in data.get("cues", [])],
            constraints=[PairConstraint(**c) for c in data.get("constraints", [])],
            scene_changes=[SceneChange(**s) for s in data.get("scene_changes", [])],
        )


def normalize_sheet(sheet_in: SheetIn) -> NormalizedSheet:
    """把 Pydantic 入参规范化为内部模型，并做引用/编号完整性检查。"""
    errors: list[str] = []

    cues: list[Cue] = []
    seen_codes: set[str] = set()
    for cue in sheet_in.cues:
        code = cue.code.strip()
        if code in seen_codes:
            errors.append(f"口令编号重复：{code}")
        seen_codes.add(code)
        cues.append(
            Cue(
                code=code,
                name=(cue.name or "").strip(),
                earliest=int(cue.earliest),
                latest=int(cue.latest),
            )
        )

    constraints: list[PairConstraint] = []
    for i, con in enumerate(sheet_in.constraints, start=1):
        before = con.before.strip()
        after = con.after.strip()
        if before not in seen_codes:
            errors.append(f"第 {i} 条约束的先口令 {before!r} 不在口令表中")
        if after not in seen_codes:
            errors.append(f"第 {i} 条约束的后口令 {after!r} 不在口令表中")
        gap = int(con.min_interval) + (1 if con.strict else 0)
        constraints.append(PairConstraint(before=before, after=after, min_interval=gap))

    scene_changes: list[SceneChange] = []
    seen_scene: set[str] = set()
    for i, sc in enumerate(sheet_in.scene_changes, start=1):
        code = sc.code.strip()
        if code in seen_scene:
            errors.append(f"换景编号重复：{code}")
        seen_scene.add(code)
        refs = {
            "开工": sc.start.strip(),
            "收工": sc.finish.strip(),
            "熄灯": sc.lights_out.strip(),
            "亮灯": sc.lights_on.strip(),
        }
        for role, ref in refs.items():
            if ref not in seen_codes:
                errors.append(f"换景 {code} 的{role}口令 {ref!r} 不在口令表中")
        scene_changes.append(
            SceneChange(
                code=code,
                name=(sc.name or "").strip(),
                start=refs["开工"],
                finish=refs["收工"],
                lights_out=refs["熄灯"],
                lights_on=refs["亮灯"],
            )
        )

    if errors:
        raise SheetStructureError(errors)

    return NormalizedSheet(
        title=(sheet_in.title or "").strip(),
        cues=cues,
        constraints=constraints,
        scene_changes=scene_changes,
    )
