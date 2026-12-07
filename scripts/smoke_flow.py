"""端到端冒烟：对正在运行的服务走一遍完整业务流程。

用法：
    .venv/bin/python scripts/smoke_flow.py [BASE_URL]
默认 http://127.0.0.1:8000

前置：已启动 uvicorn / docker compose 服务。
退出码非 0 表示有断言失败。
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"

PASS = 0
FAILURES: list[str] = []


def step(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    if cond:
        PASS += 1
        print(f"  PASS  {name}" + (f"  [{detail}]" if detail else ""))
    else:
        FAILURES.append(f"{name} {detail}")
        print(f"  FAIL  {name}  {detail}")


def load_example(name: str) -> dict:
    return json.loads((ROOT / "examples" / name).read_text(encoding="utf-8"))


def validate_witness(payload: dict, w: dict) -> list[str]:
    """用与求解器相同的口径独立复核一份排法。"""
    problems: list[str] = []
    cues = {c["code"]: c for c in payload["cues"]}
    for code, t in w.items():
        if code not in cues:
            problems.append(f"未知口令 {code}")
        elif not (cues[code]["earliest"] <= t <= cues[code]["latest"]):
            problems.append(f"{code}={t} 越界")
    for con in payload.get("constraints", []):
        if w[con["after"]] - w[con["before"]] < con["min_interval"]:
            problems.append(f"约束 {con['before']}->{con['after']} 违反")
    for sc in payload.get("scene_changes", []):
        if not w[sc["start"]] < w[sc["finish"]]:
            problems.append(f"{sc['code']} 开工未早于收工")
        if not w[sc["lights_out"]] < w[sc["lights_on"]]:
            problems.append(f"{sc['code']} 熄灯未早于亮灯")
        if w[sc["start"]] < w[sc["lights_out"]] or w[sc["finish"]] > w[sc["lights_on"]]:
            # 露景见证本来就应违反暗场包含；这里仅在“声称安全”的场景下才算问题
            pass
    return problems


def wait_for_health(client: httpx.Client, tries: int = 40) -> None:
    for i in range(tries):
        try:
            r = client.get("/api/health", timeout=2)
            if r.status_code == 200:
                return
        except httpx.TransportError:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"服务在 {tries * 0.5}s 内未就绪：{BASE}")


def independent_packing_check(payload: dict, report: dict) -> list[str]:
    """不信任服务端结论：按返回的开场清单与归属，独立模拟整场取还。"""
    problems: list[str] = []
    stacks = {b["box"]: list(b["opening_stack_top_to_bottom"]) for b in report["boxes"]}
    assignment = dict(report["assignments"])
    capacities = {b["code"]: b["capacity"] for b in payload["boxes"]}
    thickness = {f["code"]: f["thickness"] for f in payload["flats"]}

    # 容量与归属合法性
    for b in report["boxes"]:
        total = sum(thickness[c] for c in b["opening_stack_top_to_bottom"])
        if total > capacities[b["box"]]:
            problems.append(f"箱 {b['box']} 超容：{total}>{capacities[b['box']]}")
    stacked = [c for b in report["boxes"] for c in b["opening_stack_top_to_bottom"]]
    if sorted(stacked) != sorted(f["code"] for f in payload["flats"]):
        problems.append("开场清单未覆盖全部景片或有重复")
    for f in payload["flats"]:
        if assignment.get(f["code"]) not in f["allowed_boxes"]:
            problems.append(f"景片 {f['code']} 归属箱不在可用箱内")

    outside: set[str] = set()
    for step_no, (op, got) in enumerate(
        zip(payload["operations"], report["operations"]), start=1
    ):
        flat = op["flat"]
        box = assignment.get(flat)
        if got.get("box") != box:
            problems.append(f"第{step_no}步指示箱子与归属不一致")
        if op["action"] in ("fetch", "取", "取片"):
            if flat in outside:
                problems.append(f"第{step_no}步取了箱外景片 {flat}")
                continue
            if not stacks[box] or stacks[box][0] != flat:
                problems.append(
                    f"第{step_no}步箱顶是 {stacks[box][0] if stacks[box] else '空箱'}，取不到 {flat}"
                )
            else:
                stacks[box].pop(0)
            outside.add(flat)
        else:
            if flat not in outside:
                problems.append(f"第{step_no}步还了箱内景片 {flat}")
                continue
            stacks[box].insert(0, flat)
            outside.discard(flat)
    if outside:
        problems.append(f"散场未归箱：{sorted(outside)}")
    return problems


def main() -> int:
    print(f"== 冒烟测试目标：{BASE} ==")
    with httpx.Client(base_url=BASE, timeout=15) as client:
        wait_for_health(client)

        # 0. 文档与健康检查
        r = client.get("/docs")
        step("GET /docs 返回 200", r.status_code == 200 and "swagger" in r.text.lower(),
             f"status={r.status_code}")
        r = client.get("/openapi.json")
        spec = r.json()
        step("OpenAPI 含 /api/verify", "/api/verify" in spec["paths"])
        step("OpenAPI 含 /api/claim", "/api/claim" in spec["paths"])
        r = client.get("/api/health")
        health = r.json()
        step("健康检查 ok", health.get("ok") is True, json.dumps(health, ensure_ascii=False))
        print(f"    当前编号 = {health.get('current_number')}")

        r = client.get("/api/rules")
        step("规则语义接口", r.status_code == 200 and "dark_containment" in r.json())

        r = client.get("/api/verify/current")
        vc = r.json()
        step("GET /api/verify/current 读库核查",
             r.status_code == 200 and vc["report"]["exposure_count"] == 1
             and vc["claim_gate"]["claimable"] is False,
             f"gate={vc.get('claim_gate', {}).get('claimable')}")

        # 1. 当前表应为种子 1 号
        r = client.get("/api/revisions/current")
        cur = r.json()
        step("初始当前编号为 1", cur["revision"]["number"] == 1,
             f"number={cur['revision']['number']}")
        step("1 号表领单状态 open", cur["revision"]["claim_state"] == "open",
             cur["revision"]["claim_state"])
        step("1 号 claim_gate 判定不可领且带原因",
             cur["claim_gate"]["claimable"] is False and bool(cur["claim_gate"]["reason"]),
             cur["claim_gate"].get("reason", ""))

        # 2. 核查 1 号风险表（直接用示例文件，等价于 /docs 粘贴）
        risk = load_example("sheet_risks.json")
        r = client.post("/api/verify", json=risk)
        rep = r.json()
        step("核查接口 200", r.status_code == 200, f"status={r.status_code}")
        step("1 号表基础可行", rep.get("solvable") is True)
        step("核查发现 1 次露景", rep.get("exposure_count") == 1,
             f"count={rep.get('exposure_count')}")
        exposures = rep.get("exposures", [])
        step("露景换景是 SC1", bool(exposures) and exposures[0]["code"] == "SC1",
             json.dumps([e["code"] for e in exposures], ensure_ascii=False))
        sc1 = exposures[0]
        w = sc1.get("witness_schedule") or {}
        step("露景排法列出每条口令时刻（11 条）", len(w) == len(risk["cues"]),
             f"got {len(w)}: {w}")
        problems = validate_witness(risk, w)
        step("露景排法满足全部合法约束", not problems, str(problems))
        step("见证确实露景（开工<熄灯 或 收工>亮灯）",
             w.get("S1", 0) < w.get("LO1", 1) or w.get("LF1", 0) > w.get("ON1", -1),
             f"S1={w.get('S1')} LO1={w.get('LO1')} LF1={w.get('LF1')} ON1={w.get('ON1')}")
        step("见证时刻均为整数秒", all(isinstance(v, int) for v in w.values()))
        print(f"    SC1 露景类型：{sc1.get('violation')}")
        print(f"    SC1 露景排法：{json.dumps(w, ensure_ascii=False)}")

        # 中文键/别名入站也应可用
        alias_payload = {"口令": [{"口令编号": "A", "最早": 0, "最晚": 5},
                                 {"口令编号": "B", "最早": 6, "最晚": 10}],
                        "换景": [{"编号": "SC", "开工口令": "A", "收工口令": "B",
                                  "熄灯口令": "A", "亮灯口令": "B"}]}
        r = client.post("/api/verify", json=alias_payload)
        step("中文别名载荷可核查", r.status_code == 200 and r.json().get("solvable"),
             r.text[:200])

        # 3. 凭 1 号领单 → 必须 409 拦截
        r = client.post("/api/claim", json={"number": 1, "claimant": "舞监"})
        body = r.json()
        step("1 号领单被拒 409", r.status_code == 409 and body.get("error") == "scene_exposed",
             f"status={r.status_code} error={body.get('error')}")
        step("拒领响应带露景报告",
             bool(body.get("report", {}).get("exposures")), "")
        r = client.get("/api/revisions/1")
        step("拒领后 1 号仍为 open", r.json()["revision"]["claim_state"] == "open")

        # 4. 无解修订 → 409 退回，原表不变
        bad = load_example("sheet_infeasible.json")
        r = client.post("/api/revisions", json=bad)
        body = r.json()
        step("无解修订被退回 409", r.status_code == 409 and body.get("error") == "revision_infeasible",
             f"status={r.status_code} error={body.get('error')}")
        step("退回响应含正环冲突", bool(body.get("report", {}).get("conflict")), "")
        r = client.get("/api/revisions/current")
        cur = r.json()
        step("退回后当前编号仍是 1", cur["revision"]["number"] == 1)
        step("退回后领单状态仍是 open", cur["revision"]["claim_state"] == "open")
        r = client.get("/api/revisions")
        numbers = [x["number"] for x in r.json()["revisions"]]
        step("无解修订没有产生新编号", numbers == [1], str(numbers))

        # 5. 安全修订 → 201 成为 2 号当前
        safe = load_example("sheet_safe.json")
        r = client.post("/api/revisions", json=safe)
        body = r.json()
        step("安全修订生效 201", r.status_code == 201, f"status={r.status_code} {r.text[:200]}")
        step("新编号为 2 且为当前", body["revision"]["number"] == 2 and body["revision"]["is_current"] is True)
        step("2 号核查 all_dark", body["report"]["all_dark"] is True,
             f"exposure_count={body['report']['exposure_count']}")
        step("2 号 claim_gate 判定可领", body["claim_gate"]["claimable"] is True,
             body["claim_gate"].get("reason", ""))
        step("2 号无露景", body["report"]["exposure_count"] == 0)
        r = client.get("/api/revisions/1")
        step("1 号已不再是当前", r.json()["revision"]["is_current"] is False)

        # 6. 领 2 号 → 成功
        r = client.post("/api/claim", json={"number": 2, "claimant": "舞监·小李"})
        body = r.json()
        step("2 号领单成功 200", r.status_code == 200 and body.get("ok") is True,
             f"status={r.status_code} {r.text[:200]}")
        step("回执编号/领单人", body.get("receipt", {}).get("number") == 2
             and body["receipt"].get("claimant") == "舞监·小李", json.dumps(body.get("receipt"), ensure_ascii=False))
        step("成功响应附参考排法", bool(body.get("reference_schedule")))
        r = client.get("/api/revisions/2")
        step("2 号领单状态变为 claimed", r.json()["revision"]["claim_state"] == "claimed")
        step("2 号记录领单人", r.json()["revision"]["claimant"] == "舞监·小李")

        # 7. 旧编号 1 再领 → 410 停发
        r = client.post("/api/claim", json={"number": 1})
        body = r.json()
        step("旧编号 1 领单 → 410", r.status_code == 410 and body.get("error") == "old_sheet_stopped",
             f"status={r.status_code} error={body.get('error')}")
        step("410 响应告知当前编号 2", body.get("current_number") == 2)

        # 8. 重复领 2 号 → 幂等回执
        r = client.post("/api/revisions/2/claim", json={"claimant": "舞监·小李"})
        body = r.json()
        step("路径别名领单幂等 200", r.status_code == 200 and body.get("already_claimed") is True,
             f"status={r.status_code}")

        # 9. 已领状态下再提交无解修订 → 退回，2 号表与 claimed 状态沿用
        r = client.post("/api/revisions", json=bad)
        step("第二次无解修订仍 409", r.status_code == 409)
        r = client.get("/api/revisions/current")
        cur = r.json()
        step("当前仍是 2 号", cur["revision"]["number"] == 2)
        step("领单状态沿用 claimed", cur["revision"]["claim_state"] == "claimed",
             cur["revision"]["claim_state"])
        step("领单人未被改动", cur["revision"]["claimant"] == "舞监·小李")

        # 10. 不存在编号 → 404
        r = client.post("/api/claim", json={"number": 999})
        step("不存在编号领单 → 404", r.status_code == 404)

        # 11. 审计日志
        r = client.get("/api/claim-log")
        logs = r.json()["logs"]
        results = {x["result"] for x in logs}
        step("审计含 blocked_exposed", "blocked_exposed" in results, str(results))
        step("审计含 issued", "issued" in results)
        step("审计含 stale_number", "stale_number" in results)
        step("审计含 already_claimed", "already_claimed" in results)
        print("    领单审计结果序列：", [x["result"] for x in logs][:10])

        # 12. 示例接口与首页
        r = client.get("/api/examples/safe")
        step("示例接口 safe", r.status_code == 200 and r.json()["sheet"]["title"].startswith("木偶戏"))
        r = client.get("/")
        step("首页 HTML 200", r.status_code == 200 and "木偶戏" in r.text)

        # ================================================================
        # 13. 装箱试排（巡演薄景片）
        # ================================================================
        print("\n-- 装箱试排 --")
        r = client.get("/api/packing/rules")
        step("装箱规则口径接口", r.status_code == 200 and "fetch_rule" in r.json())

        spec = client.get("/openapi.json").json()
        step("OpenAPI 含 /api/packing/rehearse", "/api/packing/rehearse" in spec["paths"])
        step("OpenAPI 含装箱示例接口", "/api/packing/examples/{name}" in spec["paths"])

        # 13.1 可行示例
        feasible = load_example("packing_feasible.json")
        r = client.post("/api/packing/rehearse", json=feasible)
        body = r.json()
        step("可行试排 200 且 feasible=true",
             r.status_code == 200 and body.get("feasible") is True, r.text[:200])
        step("返回 3 只箱开场清单",
             len(body.get("boxes", [])) == 3
             and all(b.get("opening_stack_top_to_bottom") for b in body["boxes"]))
        stacked = sorted(c for b in body["boxes"] for c in b["opening_stack_top_to_bottom"])
        step("开场清单覆盖全部 6 片且不重不漏",
             stacked == sorted(f["code"] for f in feasible["flats"]), str(stacked))
        for b in body["boxes"]:
            step(f"箱 {b['box']} 厚度 {b['used_thickness']}<=容量 {b['capacity']}",
                 b["used_thickness"] <= b["capacity"])
            for f in feasible["flats"]:
                if f["code"] in b["opening_stack_top_to_bottom"]:
                    step(f"景片 {f['code']} 装入可用箱 {b['box']}",
                         b["box"] in f["allowed_boxes"])
        ops = body.get("operations", [])
        step("每次取还都标明箱子", len(ops) == len(feasible["operations"])
             and all(o.get("box") for o in ops))
        step("取还指示带换景名称", ops and bool(ops[0].get("scene_name")))
        step("响应声明已通过逐步模拟复核", body.get("verified_by_simulation") is True)
        # 独立复核：按返回的开场清单再模拟一遍箱顶规则
        independent = independent_packing_check(feasible, body)
        step("冒烟端独立模拟全部取还成功", independent == [], str(independent))

        # 13.2 别名路径等价
        r2 = client.post("/api/packing", json=feasible)
        step("别名 /api/packing 与正式路径等价",
             r2.status_code == 200 and r2.json().get("feasible") is True)

        # 13.3 还片挡住下次取片 => order_conflict
        blocked = load_example("packing_blocked.json")
        r = client.post("/api/packing/rehearse", json=blocked)
        body = r.json()
        step("挡片试排 feasible=false", r.status_code == 200 and body.get("feasible") is False)
        step("原因码 order_conflict", body.get("reason") == "order_conflict",
             body.get("reason"))
        step("给出 return_blocks_next_fetch 冲突",
             any(c.get("code") == "return_blocks_next_fetch"
                 for c in body.get("hard_conflicts", [])),
             json.dumps(body.get("hard_conflicts"), ensure_ascii=False))
        step("冲突定位第 5 步 P1 被 P2 挡",
             any(c.get("index") == 5 and c.get("flat") == "P1"
                 and c.get("blocker") == "P2"
                 for c in body.get("hard_conflicts", [])))

        # 13.4 封箱试排：保留封箱清单的开场装法
        sealed = load_example("packing_sealed.json")
        r = client.post("/api/packing/rehearse", json=sealed)
        body = r.json()
        step("封箱试排可行", r.status_code == 200 and body.get("feasible") is True,
             r.text[:200])
        b1 = next(b for b in body["boxes"] if b["box"] == "B1")
        step("B1 标记 sealed", b1.get("sealed") is True)
        step("B1 开场清单等于封箱清单（顶到底）",
             b1["opening_stack_top_to_bottom"] == ["P3", "P1", "P2"],
             str(b1["opening_stack_top_to_bottom"]))
        independent = independent_packing_check(sealed, body)
        step("封箱方案独立模拟通过", independent == [], str(independent))

        # 13.5 封箱顺序与取片矛盾 => order_conflict
        bad_sealed = dict(sealed)
        bad_sealed = json.loads(json.dumps(sealed))  # 深拷贝
        bad_sealed["sealed_boxes"] = [{"box": "B1", "sealed_flats": ["P1", "P3", "P2"]}]
        r = client.post("/api/packing/rehearse", json=bad_sealed)
        body = r.json()
        step("封箱顺序矛盾被判不可行", body.get("feasible") is False
             and body.get("reason") == "order_conflict", body.get("reason"))

        # 13.6 容量不足 => capacity_exceeded
        cap = load_example("packing_capacity.json")
        r = client.post("/api/packing/rehearse", json=cap)
        body = r.json()
        step("容量不足 feasible=false", body.get("feasible") is False)
        step("原因码 capacity_exceeded", body.get("reason") == "capacity_exceeded",
             body.get("reason"))
        step("容量原因可读", any("厚度" in d for d in body.get("details", [])))

        # 13.7 取还记录矛盾：取箱外景片 / 散场未归箱
        conflict_payload = json.loads(json.dumps(feasible))
        conflict_payload["operations"] = [
            {"scene": "SC1", "action": "fetch", "flat": "P1"},
            {"scene": "SC1", "action": "fetch", "flat": "P1"},
            {"scene": "SC1", "action": "return", "flat": "P1"},
        ]
        r = client.post("/api/packing/rehearse", json=conflict_payload)
        body = r.json()
        step("取箱外景片 => record_conflict",
             body.get("feasible") is False and body.get("reason") == "record_conflict",
             body.get("reason"))

        not_back = json.loads(json.dumps(feasible))
        not_back["operations"] = [{"scene": "SC1", "action": "fetch", "flat": "P1"}]
        r = client.post("/api/packing/rehearse", json=not_back)
        body = r.json()
        step("散场未归箱 => record_conflict",
             body.get("feasible") is False and body.get("reason") == "record_conflict")

        # 13.8 未知换景编号 => unknown_scene
        unknown = json.loads(json.dumps(feasible))
        unknown["operations"][0]["scene"] = "SC999"
        r = client.post("/api/packing/rehearse", json=unknown)
        body = r.json()
        step("未知换景 => unknown_scene",
             body.get("feasible") is False and body.get("reason") == "unknown_scene",
             body.get("reason"))

        # 13.9 结构非法 => 422
        bad_struct = json.loads(json.dumps(feasible))
        bad_struct["flats"][0]["allowed_boxes"] = ["NOPE"]
        r = client.post("/api/packing/rehearse", json=bad_struct)
        step("引用不存在的箱子 => 422", r.status_code == 422
             and r.json().get("error") == "invalid_packing_plan")

        only_one_box = json.loads(json.dumps(feasible))
        only_one_box["boxes"] = feasible["boxes"][:1]
        r = client.post("/api/packing/rehearse", json=only_one_box)
        step("只有 1 只箱 => 422（要求 2～3 只）", r.status_code == 422)

        # 13.10 不存在的口令表编号 => 404
        missing_rev = json.loads(json.dumps(feasible))
        missing_rev["revision_number"] = 999
        r = client.post("/api/packing/rehearse", json=missing_rev)
        step("口令表编号不存在 => 404", r.status_code == 404
             and r.json().get("error") == "revision_not_found")

        # 13.11 内置示例接口与中文别名载荷
        for name in ("feasible", "blocked", "sealed", "capacity"):
            r = client.get(f"/api/packing/examples/{name}")
            step(f"装箱示例 {name}", r.status_code == 200 and "plan" in r.json())
        r = client.get("/api/packing/examples/nope")
        step("未知装箱示例 => 404", r.status_code == 404)

        cn_payload = {
            "景片": [
                {"景片编号": "甲", "厚度": 2, "可用箱子": ["一号", "二号"]},
                {"景片编号": "乙", "厚度": 3, "可用箱子": ["一号"]},
            ],
            "箱子": [
                {"箱子编号": "一号", "可叠总厚度": 10},
                {"箱子编号": "二号", "可叠总厚度": 10},
            ],
            "取还顺序": [
                {"换景编号": "SC1", "动作": "取", "景片编号": "甲"},
                {"换景编号": "SC1", "动作": "还", "景片编号": "甲"},
            ],
        }
        r = client.post("/api/packing/rehearse", json=cn_payload)
        step("中文别名装箱载荷可行", r.status_code == 200
             and r.json().get("feasible") is True, r.text[:200])

    print(f"\n== 结果：{PASS} 项通过，{len(FAILURES)} 项失败 ==")
    if FAILURES:
        for f in FAILURES:
            print("  -", f)
        return 1
    print("冒烟全流程通过 ✅")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
