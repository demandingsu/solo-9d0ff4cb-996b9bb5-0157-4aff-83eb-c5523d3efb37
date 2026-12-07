"""装箱试排接口的内置演示载荷（与 examples/packing_*.json 一致）。

PACKING_FEASIBLE_PAYLOAD   —— 可行试排：6 片景片、3 只箱、SC1/SC2 整场取还。
PACKING_BLOCKED_PAYLOAD    —— 还片挡住下次取片：任何开场装法都不可行。
PACKING_SEALED_PAYLOAD     —— 一只箱已封好：保留封箱清单的开场装法。
PACKING_CAPACITY_PAYLOAD   —— 容量装不下：可用箱可叠总厚度不足。
"""

from __future__ import annotations

PACKING_FEASIBLE_PAYLOAD: dict = {
    "title": "《夜林奇遇》巡演装箱试排 · 可行示例（6 片 / 3 箱）",
    "revision_number": 1,
    "flats": [
        {"code": "P1", "name": "森林·左片", "thickness": 3, "allowed_boxes": ["B1", "B2"]},
        {"code": "P2", "name": "森林·右片", "thickness": 5, "allowed_boxes": ["B1"]},
        {"code": "P3", "name": "树桩片", "thickness": 2, "allowed_boxes": ["B1", "B2"]},
        {"code": "P4", "name": "木偶台底片", "thickness": 4, "allowed_boxes": ["B2", "B3"]},
        {"code": "P5", "name": "木偶台背片", "thickness": 4, "allowed_boxes": ["B3"]},
        {"code": "P6", "name": "夜空片", "thickness": 6, "allowed_boxes": ["B2", "B3"]},
    ],
    "boxes": [
        {"code": "B1", "name": "一号箱", "capacity": 12},
        {"code": "B2", "name": "二号箱", "capacity": 10},
        {"code": "B3", "name": "三号箱", "capacity": 12},
    ],
    "sealed_boxes": [],
    "operations": [
        {"scene": "SC1", "action": "fetch", "flat": "P1"},
        {"scene": "SC1", "action": "return", "flat": "P1"},
        {"scene": "SC2", "action": "fetch", "flat": "P4"},
        {"scene": "SC2", "action": "fetch", "flat": "P5"},
        {"scene": "SC2", "action": "return", "flat": "P5"},
        {"scene": "SC2", "action": "return", "flat": "P4"},
    ],
}

PACKING_BLOCKED_PAYLOAD: dict = {
    "title": "《夜林奇遇》装箱试排 · 还片挡住下次取片（无解示例）",
    "revision_number": 1,
    "flats": [
        {"code": "P1", "name": "森林·左片", "thickness": 3, "allowed_boxes": ["B1"]},
        {"code": "P2", "name": "森林·右片", "thickness": 5, "allowed_boxes": ["B1"]},
    ],
    "boxes": [
        {"code": "B1", "name": "一号箱", "capacity": 20},
        {"code": "B2", "name": "二号箱", "capacity": 20},
    ],
    "sealed_boxes": [],
    "operations": [
        {"scene": "SC1", "action": "fetch", "flat": "P1"},
        {"scene": "SC1", "action": "return", "flat": "P1"},
        {"scene": "SC1", "action": "fetch", "flat": "P2"},
        {"scene": "SC2", "action": "return", "flat": "P2"},
        {"scene": "SC2", "action": "fetch", "flat": "P1"},
        {"scene": "SC2", "action": "return", "flat": "P1"},
    ],
}

PACKING_SEALED_PAYLOAD: dict = {
    "title": "《夜林奇遇》装箱试排 · 一号箱已封箱（保留封箱开场装法）",
    "revision_number": 1,
    "flats": [
        {"code": "P1", "name": "森林·左片", "thickness": 3, "allowed_boxes": ["B1", "B2"]},
        {"code": "P2", "name": "森林·右片", "thickness": 5, "allowed_boxes": ["B1"]},
        {"code": "P3", "name": "树桩片", "thickness": 2, "allowed_boxes": ["B1", "B2"]},
        {"code": "P4", "name": "木偶台底片", "thickness": 4, "allowed_boxes": ["B2", "B3"]},
        {"code": "P5", "name": "木偶台背片", "thickness": 4, "allowed_boxes": ["B3"]},
        {"code": "P6", "name": "夜空片", "thickness": 6, "allowed_boxes": ["B2", "B3"]},
    ],
    "boxes": [
        {"code": "B1", "name": "一号箱（已封）", "capacity": 12},
        {"code": "B2", "name": "二号箱", "capacity": 12},
        {"code": "B3", "name": "三号箱", "capacity": 12},
    ],
    "sealed_boxes": [
        {"box": "B1", "sealed_flats": ["P3", "P1", "P2"]}
    ],
    "operations": [
        {"scene": "SC1", "action": "fetch", "flat": "P3"},
        {"scene": "SC1", "action": "return", "flat": "P3"},
        {"scene": "SC2", "action": "fetch", "flat": "P4"},
        {"scene": "SC2", "action": "fetch", "flat": "P5"},
        {"scene": "SC2", "action": "return", "flat": "P5"},
        {"scene": "SC2", "action": "return", "flat": "P4"},
    ],
}

PACKING_CAPACITY_PAYLOAD: dict = {
    "title": "《夜林奇遇》装箱试排 · 容量不足（无解示例）",
    "revision_number": 1,
    "flats": [
        {"code": "P1", "name": "厚景片甲", "thickness": 8, "allowed_boxes": ["B1"]},
        {"code": "P2", "name": "厚景片乙", "thickness": 8, "allowed_boxes": ["B1"]},
        {"code": "P3", "name": "薄景片丙", "thickness": 3, "allowed_boxes": ["B1", "B2"]},
    ],
    "boxes": [
        {"code": "B1", "name": "一号箱", "capacity": 10},
        {"code": "B2", "name": "二号箱", "capacity": 10},
    ],
    "sealed_boxes": [],
    "operations": [
        {"scene": "SC1", "action": "fetch", "flat": "P3"},
        {"scene": "SC1", "action": "return", "flat": "P3"},
    ],
}
