#!/usr/bin/env python3
"""展厅规则换版试查驱动。

通过 captionshelf 的真实 HTTP 契约执行：
  GET  /healthz, GET /versions
  POST /playback/inspect   （运营角色：召回/排序诊断，即“字幕检索诊断接口”）
  POST /playback           （在线签发：判断旧/新规则实际能签发哪些校样）
  POST /publications       （迟到档案入库、新规则试查版次、并发新目录发布）

四道闸：
  G1 时序/交接：单厅校样冻结前齐全且首场轮映不早于切换时刻；
  G2 时间语义：往期场次试查只认该场时刻已到达的档案，倒填日期不算；
  G3 规则等价：新规则不得漏掉旧规则能签发的本厅校样；
  G4 试查有效性：试查绑定发布游标，期间新目录成功发布导致游标前进，则该轮试查不生效。

所有原始请求/响应落盘到 evidence/，汇总写入 result.json。
仅使用标准库。
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EVIDENCE = ROOT / "evidence"


class Client:
    def __init__(self, base_url: str, token: str):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(self, method: str, path: str, body: dict | None = None, timeout: int = 10):
        data = None
        headers = {"Authorization": f"Bearer {self.token}"}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                return resp.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            try:
                payload = json.loads(raw) if raw else None
            except json.JSONDecodeError:
                payload = {"raw": raw}
            return exc.code, payload

    def wait_ready(self, attempts: int = 60):
        for _ in range(attempts):
            try:
                status, health = self.call("GET", "/healthz")
                if status == 200 and health:
                    return health
            except OSError:
                pass
            time.sleep(0.5)
        raise RuntimeError("diagnostic service did not become ready")


def dump_evidence(name: str, record: dict) -> None:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / f"{name}.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def post_query(client: Client, step: str, path: str, query: dict) -> dict:
    status, data = client.call("POST", path, query)
    dump_evidence(step, {"path": path, "request": query, "http_status": status, "response": data})
    if status != 200:
        raise RuntimeError(f"{step}: {path} failed with {status}: {data}")
    return data


def publish(client: Client, step: str, envelope: dict, expect_status: int = 201) -> tuple[int, dict]:
    status, data = client.call("POST", "/publications", envelope)
    dump_evidence(step, {"path": "/publications", "request": envelope,
                         "http_status": status, "response": data})
    if status != expect_status:
        raise RuntimeError(f"{step}: publication expected {expect_status}, got {status}: {data}")
    return status, data


def issued_ids(playback: dict) -> set[str]:
    return {item["id"] for item in playback.get("items", [])} if playback.get("status") == "release-caption-package" else set()


def ranking_ids(inspect: dict) -> list[str]:
    return [row["id"] for row in inspect.get("ranking", {}).get("results", [])]


def hall_query(scenario: dict, hall: dict, at: int | None = None) -> dict:
    q = {
        "text": scenario["trial_query"]["text"],
        "context": dict(scenario["trial_query"]["context"], zone=hall["zone"]),
        "limit": scenario["trial_query"]["limit"],
    }
    if at is not None:
        q["at"] = at
    return q


def evaluate_round(client, scenario, round_name: str, cursor_hint: int | None) -> dict:
    """对每个展厅跑 inspect + playback，返回逐厅证据。"""
    halls_out = {}
    for hall in scenario["halls"]:
        zone = hall["zone"]
        q = hall_query(scenario, hall)
        insp = post_query(client, f"{round_name}_inspect_{zone}", "/playback/inspect", q)
        play = post_query(client, f"{round_name}_playback_{zone}", "/playback", q)
        halls_out[zone] = {
            "hall": hall["name"],
            "query": q,
            "inspect_cursor": insp.get("released_cursor"),
            "playback_cursor": play.get("cursor"),
            "inspect_recall": insp.get("recall"),
            "ranking_cause": insp.get("ranking", {}).get("cause"),
            "ranking_results": insp.get("ranking", {}).get("results"),
            "ranking_removed": insp.get("ranking", {}).get("revision_to_order", {}).get("removed"),
            "ranking_funnel": insp.get("ranking", {}).get("funnel"),
            "ranking_evidence": insp.get("ranking", {}).get("evidence"),
            "playback_status": play.get("status"),
            "playback_reason": play.get("reason"),
            "issued_ids": sorted(issued_ids(play)),
            "ordering_rejected": play.get("ordering", {}).get("rejected"),
        }
    cursors = {h["inspect_cursor"] for h in halls_out.values()} | {h["playback_cursor"] for h in halls_out.values()}
    return {"halls": halls_out, "cursors": sorted(c for c in cursors if c is not None)}


def gate1_timing(scenario) -> dict:
    policy = scenario["rollout_policy"]
    out = {}
    for hall in scenario["halls"]:
        ready_ok = hall["proofs_ready_at"] <= policy["proof_freeze_at"]
        show_ok = hall["first_show_at"] >= policy["switch_at"]
        out[hall["zone"]] = {
            "pass": ready_ok and show_ok,
            "proofs_ready_at": hall["proofs_ready_at"],
            "proof_freeze_at": policy["proof_freeze_at"],
            "first_show_at": hall["first_show_at"],
            "switch_at": policy["switch_at"],
            "ready_before_freeze": ready_ok,
            "show_after_switch": show_ok,
            "reasons": [r for r, ok in [
                ("校样晚于冻结截止", not ready_ok),
                ("首场早于切换时刻", not show_ok),
            ] if ok],
        }
    return out


def gate2_past_session(client, scenario) -> dict:
    past = scenario["past_session"]
    q = dict(past["query"])
    q["at"] = past["at"]
    insp = post_query(client, "gate2_past_inspect", "/playback/inspect", q)
    play = post_query(client, "gate2_past_playback", "/playback", q)
    ids = set(ranking_ids(insp)) | issued_ids(play)
    must_not = set(past["must_not_hit"])
    must_hit = set(past["must_hit"])
    return {
        "at": past["at"],
        "inspect_cursor": insp.get("released_cursor"),
        "ranking_ids": ranking_ids(insp),
        "playback_status": play.get("status"),
        "playback_ids": sorted(issued_ids(play)),
        "must_not_hit": sorted(must_not),
        "must_hit": sorted(must_hit),
        "backdated_record_excluded": not (must_not & ids),
        "legit_past_proof_present": must_hit <= ids,
        "pass": not (must_not & ids) and must_hit <= ids and insp.get("released_cursor") == 1,
        "naive_date_only_would_count": True,
        "naive_note": "arc-h4-late 自带倒填 begin/updated=9900，若只按 begin<=at<until 且 updated<=at 的自报日期过滤，在 at=10000 会被误计；"
                      "本系统按发布/事件到达时钟与历史帧裁剪：它在 cursor2(effective=10600) 才入库，at=10000 的帧只到 cursor1，且事件通道把 committed updated 记为到达时刻 10600。",
    }


def gate3_regression(scenario, old_round: dict, new_round: dict, round_key: str) -> dict:
    out = {}
    for hall in scenario["halls"]:
        zone = hall["zone"]
        old_issued = set(old_round["halls"][zone]["issued_ids"])
        new_issued = set(new_round["halls"][zone]["issued_ids"])
        proofs = set(hall["proof_ids"])
        old_proof_issued = proofs & old_issued
        new_proof_issued = proofs & new_issued
        missed = sorted(old_proof_issued - new_proof_issued)
        out[zone] = {
            "proof_ids": hall["proof_ids"],
            "old_rule_issued_proofs": sorted(old_proof_issued),
            "new_rule_issued_proofs": sorted(new_proof_issued),
            "new_rule_missed": missed,
            "pass": not missed,
        }
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://127.0.0.1:18219")
    ap.add_argument("--token", default="field-demo-local")
    ap.add_argument("--scenario", default=str(ROOT / "scenario.json"))
    args = ap.parse_args()

    scenario = json.loads(Path(args.scenario).read_text(encoding="utf-8"))
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    client = Client(args.base_url, args.token)
    health0 = client.wait_ready()
    print(f"[ready] health={health0}")

    result = {"scenario": args.scenario, "base_url": args.base_url, "steps": {}}

    # 0. 初始游标（--sample 已用 scenario.initial 播种 cursor1）
    status, versions0 = client.call("GET", "/versions")
    dump_evidence("00_versions_initial", {"http_status": status, "response": versions0})
    result["steps"]["initial_health"] = health0
    result["steps"]["initial_versions"] = versions0

    # 1. 迟到的往期档案（倒填日期）入库 -> cursor2
    plan = scenario["publication_plan"]["late_archive"]["envelope"]
    st, pub_late = publish(client, "01_publish_late_archive", plan)
    print(f"[publish] late archive -> cursor {pub_late.get('cursor')} ({st})")

    # 2. 旧规则逐厅试查（服务器固定时钟 12000，帧为 cursor2，config 沿用旧包）
    old_round = evaluate_round(client, scenario, "02_old", None)
    print(f"[old] round cursors={old_round['cursors']}")

    # 2b. G2 往期场次（at=10000）迟到倒填档案排除校验
    g2 = gate2_past_session(client, scenario)
    print(f"[G2] past-session cursor={g2['inspect_cursor']} excluded={g2['backdated_record_excluded']} pass={g2['pass']}")

    # 3. 发布新召回/排序规则试查版次 -> cursor3
    plan = scenario["publication_plan"]["new_rules_trial"]["envelope"]
    st, pub_new = publish(client, "03_publish_new_rules", plan)
    print(f"[publish] new rules trial -> cursor {pub_new.get('cursor')} ({st})")

    # 4. 新规则第一轮逐厅试查（绑定 cursor3）
    new1 = evaluate_round(client, scenario, "04_new_round1", 3)
    print(f"[new-r1] round cursors={new1['cursors']}")

    # G1 / G3（第一轮）
    g1 = gate1_timing(scenario)
    g3_r1 = gate3_regression(scenario, old_round, new1, "round1")
    candidate_r1 = [h["zone"] for h in scenario["halls"]
                    if g1[h["zone"]]["pass"] and g3_r1[h["zone"]]["pass"]]
    print(f"[gates] G1+G3 round1 candidates={candidate_r1}")

    # 5. G4：试查期间另一操作员提交新目录并成功发布 -> cursor4
    plan = scenario["publication_plan"]["concurrent_catalog"]["envelope"]
    st, pub_conc = publish(client, "05_publish_concurrent_catalog", plan)
    print(f"[G4] concurrent catalog published -> cursor {pub_conc.get('cursor')} ({st})")

    # 5b. 用旧 expected_cursor=3 重提同一新目录 -> 必须 409（游标并发保护）
    stale_envelope = json.loads(json.dumps(plan))  # expected_cursor 仍为 3
    st_stale, stale_resp = client.call("POST", "/publications", stale_envelope)
    dump_evidence("06_concurrent_stale_resubmit_409",
                  {"path": "/publications", "request": stale_envelope,
                   "http_status": st_stale, "response": stale_resp})
    print(f"[G4] stale resubmit expected 409 got {st_stale}: {stale_resp.get('error') if isinstance(stale_resp, dict) else stale_resp}")

    health_mid = client.call("GET", "/healthz")[1]
    status, versions_mid = client.call("GET", "/versions")
    dump_evidence("07_versions_after_concurrent", {"http_status": status, "response": versions_mid})
    head_after_concurrent = health_mid.get("cursor")
    trial_cursor_r1 = 3
    round1_valid = head_after_concurrent == trial_cursor_r1 and set(new1["cursors"]) == {trial_cursor_r1}
    print(f"[G4] head={head_after_concurrent} trial_cursor={trial_cursor_r1} round1_valid={round1_valid}")

    # 6. 在新游标 cursor4 上重跑试查（新目录为另一节目，不改变本片校样；新规则配置随版次沿用）
    new2 = evaluate_round(client, scenario, "08_new_round2", 4)
    print(f"[new-r2] round cursors={new2['cursors']}")

    health_end = client.call("GET", "/healthz")[1]
    status, versions_end = client.call("GET", "/versions")
    dump_evidence("09_versions_final", {"http_status": status, "response": versions_end})
    head_end = health_end.get("cursor")
    round2_valid = head_end == 4 and set(new2["cursors"]) == {4}

    g3_r2 = gate3_regression(scenario, old_round, new2, "round2")
    final_list = [h["zone"] for h in scenario["halls"]
                  if g1[h["zone"]]["pass"] and g2["pass"] and g3_r2[h["zone"]]["pass"] and round2_valid]
    # 第一轮候选（已被 G4 作废，仅作证据）
    voided_r1_list = candidate_r1 if not round1_valid else []

    result.update({
        "fixed_clock": scenario["clock"],
        "timeline": {
            "seed_cursor": 1, "seed_effective": scenario["effective"],
            "late_archive_cursor": pub_late.get("cursor"), "late_archive_effective": 10600,
            "new_rules_cursor": pub_new.get("cursor"), "new_rules_effective": 12000,
            "concurrent_catalog_cursor": pub_conc.get("cursor"), "concurrent_effective": 12000,
        },
        "gate1_timing": g1,
        "gate2_past_session": g2,
        "gate3_regression_round1": g3_r1,
        "gate3_regression_round2": g3_r2,
        "gate4": {
            "round1_trial_cursor": trial_cursor_r1,
            "head_after_concurrent_cursor": head_after_concurrent,
            "concurrent_publish_status": st,
            "stale_resubmit_http_status": st_stale,
            "stale_resubmit_error": stale_resp.get("error") if isinstance(stale_resp, dict) else None,
            "round1_trial_effective": round1_valid,
            "round1_voided_candidate_list": voided_r1_list,
            "round2_trial_cursor": 4,
            "head_final_cursor": head_end,
            "round2_trial_effective": round2_valid,
        },
        "rounds": {"old_on_cursor2": old_round, "new_round1_on_cursor3": new1, "new_round2_on_cursor4": new2},
        "final_switch_zones": final_list,
        "final_switch_halls": [next(h["name"] for h in scenario["halls"] if h["zone"] == z) for z in final_list],
        "versions_final": versions_end,
    })

    out = ROOT / "result.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print("\n===== 裁决 =====")
    for h in scenario["halls"]:
        z = h["zone"]
        g1p = g1[z]["pass"]
        g3p = g3_r2[z]["pass"]
        missed = g3_r2[z]["new_rule_missed"]
        print(f"{z} {h['name']}: G1时序={'PASS' if g1p else 'FAIL '+','.join(g1[z]['reasons'])} "
              f"G3等价={'PASS' if g3p else 'FAIL 漏签发='+','.join(missed)} "
              f"-> {'启用换版' if (g1p and g3p and g2['pass'] and round2_valid) else '不启用'}")
    print(f"G2 往期迟到档案排除: {'PASS' if g2['pass'] else 'FAIL'}")
    print(f"G4 第一轮试查生效: {round1_valid}（并发发布后游标 {trial_cursor_r1}->{head_after_concurrent}）；"
          f"第二轮重跑生效: {round2_valid}（终游标 {head_end}）")
    print(f"最终实际换规则展厅: {result['final_switch_halls']}")
    print(f"result written: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
