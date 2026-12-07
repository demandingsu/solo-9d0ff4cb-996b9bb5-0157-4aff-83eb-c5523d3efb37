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

    print(f"\n== 结果：{PASS} 项通过，{len(FAILURES)} 项失败 ==")
    if FAILURES:
        for f in FAILURES:
            print("  -", f)
        return 1
    print("冒烟全流程通过 ✅")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
