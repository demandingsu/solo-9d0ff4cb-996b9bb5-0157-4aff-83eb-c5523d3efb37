"""演示用口令表载荷。

RISK_PAYLOAD      —— 初始生效的 1 号表：SC1 存在合法露景排法，SC2 已被窗口锁死为暗场。
SAFE_PAYLOAD      —— 收紧 SC1 四个窗口后的修订：所有合法排法均暗场。
INFEASIBLE_PAYLOAD —— 自相矛盾的修订（最早秒 > 最晚秒），应被退回、不替换原表。
"""

from __future__ import annotations

RISK_PAYLOAD: dict = {
    "title": "木偶戏《夜林奇遇》口令表 · 1号（演示：换景一存在露景排法）",
    "cues": [
        {"code": "OPEN",  "name": "幕启",        "earliest": 0,   "latest": 10},
        {"code": "PUPPET", "name": "木偶登场",   "earliest": 20,  "latest": 40},
        {"code": "S1",    "name": "换景一·开工",  "earliest": 60,  "latest": 90},
        {"code": "LO1",   "name": "换景一·熄灯",  "earliest": 80,  "latest": 100},
        {"code": "LF1",   "name": "换景一·收工",  "earliest": 100, "latest": 130},
        {"code": "ON1",   "name": "换景一·亮灯",  "earliest": 120, "latest": 140},
        {"code": "S2",    "name": "换景二·开工",  "earliest": 196, "latest": 205},
        {"code": "LO2",   "name": "换景二·熄灯",  "earliest": 180, "latest": 195},
        {"code": "LF2",   "name": "换景二·收工",  "earliest": 215, "latest": 220},
        {"code": "ON2",   "name": "换景二·亮灯",  "earliest": 221, "latest": 235},
        {"code": "EXIT",  "name": "散场",         "earliest": 300, "latest": 320},
    ],
    "constraints": [
        {"before": "PUPPET", "after": "S1", "min_interval": 30},
        {"before": "LF1", "after": "S2", "min_interval": 40},
        {"before": "ON1", "after": "EXIT", "min_interval": 120},
    ],
    "scene_changes": [
        {
            "code": "SC1",
            "name": "换景一：台口森林布景",
            "start": "S1", "finish": "LF1",
            "lights_out": "LO1", "lights_on": "ON1",
        },
        {
            "code": "SC2",
            "name": "换景二：木偶台",
            "start": "S2", "finish": "LF2",
            "lights_out": "LO2", "lights_on": "ON2",
        },
    ],
}

SAFE_PAYLOAD: dict = {
    "title": "木偶戏《夜林奇遇》口令表 · 修订2号（收紧换景一窗口，全排法暗场）",
    "cues": [
        {"code": "OPEN",  "name": "幕启",        "earliest": 0,   "latest": 10},
        {"code": "PUPPET", "name": "木偶登场",   "earliest": 20,  "latest": 40},
        # 保证 S1 >= LO1：开工最早 80 >= 熄灯最晚 80（同秒对齐允许）
        {"code": "S1",    "name": "换景一·开工",  "earliest": 80,  "latest": 95},
        {"code": "LO1",   "name": "换景一·熄灯",  "earliest": 70,  "latest": 80},
        # 保证 LF1 <= ON1：收工最晚 115 <= 亮灯最早 115（同秒对齐允许）
        {"code": "LF1",   "name": "换景一·收工",  "earliest": 100, "latest": 115},
        {"code": "ON1",   "name": "换景一·亮灯",  "earliest": 115, "latest": 130},
        {"code": "S2",    "name": "换景二·开工",  "earliest": 196, "latest": 205},
        {"code": "LO2",   "name": "换景二·熄灯",  "earliest": 180, "latest": 195},
        {"code": "LF2",   "name": "换景二·收工",  "earliest": 215, "latest": 220},
        {"code": "ON2",   "name": "换景二·亮灯",  "earliest": 221, "latest": 235},
        {"code": "EXIT",  "name": "散场",         "earliest": 300, "latest": 320},
    ],
    "constraints": [
        {"before": "PUPPET", "after": "S1", "min_interval": 30},
        {"before": "LF1", "after": "S2", "min_interval": 40},
        {"before": "ON1", "after": "EXIT", "min_interval": 120},
    ],
    "scene_changes": [
        {
            "code": "SC1",
            "name": "换景一：台口森林布景",
            "start": "S1", "finish": "LF1",
            "lights_out": "LO1", "lights_on": "ON1",
        },
        {
            "code": "SC2",
            "name": "换景二：木偶台",
            "start": "S2", "finish": "LF2",
            "lights_out": "LO2", "lights_on": "ON2",
        },
    ],
}

INFEASIBLE_PAYLOAD: dict = {
    "title": "木偶戏口令表 · 无解修订（最早秒晚于最晚秒，应被退回）",
    "cues": [
        {"code": "BAD", "name": "矛盾口令", "earliest": 100, "latest": 10},
        {"code": "KEEP", "name": "正常口令", "earliest": 0, "latest": 50},
    ],
    "constraints": [],
    "scene_changes": [],
}
