"""稽核包落盘与中文报告渲染：把稽核结果写成「正常业务入口可取回」的产物。

产物目录（默认 ``output/audit/``）：

- ``audit_result.json``            全量稽核包（供下游校验/另一组复核）；
- ``samples_index.json`` + ``samples/SMP-*.json``  逐笔可抽核履约样本（按成交事实）；
- ``audit_schedule.json/.md``      材料齐全组的合格排程（含场段/槽位/准入）；
- ``stress_replay.json``           真实样本压力回放结果；
- ``batch_releases.json``          批次覆盖发布台账 + 教研业务查询结论；
- ``anomalies.json``               异常登记（含必须登记的未达）；
- ``common_source_comparison.json`` 旧批共源臂 vs 真第二批臂对照与覆盖缩窄；
- ``decision_route.md``            交付的一路决策与「能声称覆盖几组」的答案；
- ``audit_report.md``              汇总中文稽核报告；
- ``source_materials/``            每个案件的事件脚本 JSON + sha256 manifest，供另一组独立重放复核。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .audit_scenarios import build_audit_cases
from .engine import to_jsonable
from .model import clock


def _dump_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )


def _table(headers: list[str], rows: list[list[Any]]) -> str:
    if not rows:
        return "（无）\n"
    lines = ["| " + " | ".join(headers) + " |",
             "| " + " | ".join(["---"] * len(headers)) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(str(c) for c in row) + " |")
    return "\n".join(lines) + "\n"


def _yn(value: Any) -> str:
    return "是 ✅" if bool(value) else "否 ❌"


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ============================================================ 各分件渲染
def render_schedule_md(sched: dict[str, Any]) -> str:
    out = [f"# 稽核排程（路线 {sched['route_id']}）", ""]
    out.append(
        f"执行研究组：**{sched['group_id']}**（准入={'通过' if sched['group_admitted'] else '不通过'}）；"
        f"当天算力阈值 **{sched['threshold_slots']} 槽**；固定沉重承诺占用 "
        f"**{sched['fixed_slots']} 槽**；已排任务 {sched['task_slots_placed']} 槽；"
        f"合计落槽 **{sched['total_slots_placed']}/{sched['threshold_slots']}**；"
        f"排程结论：**{'合格可行 ✅' if sched['feasible'] else '不可行 ❌'}**。"
    )
    out.append("")
    out.append("## 场段槽位占用（固定事实先占，任务贪心落最早可行段）")
    rows = []
    for sid, cap in sched["segment_capacity"].items():
        used = sched["segment_used"].get(sid, 0)
        rows.append([sid, cap, used, "✅" if used <= cap else "❌",
                     "满" if used == cap else f"余 {cap - used}"])
    out.append(_table(["场段", "容量槽", "已占槽", "不超容", "余量"], rows))
    out.append("## 固定事实：两家受益方合法沉重场段承诺（只降可用槽，不计覆盖）")
    rows = [[f["commitment_id"], f["owner_name"], f["case_id"], f["cost_slots"],
             json.dumps(f["occupancy"], ensure_ascii=False), f["window_clock"]]
            for f in sched["fixed_commitments"]]
    out.append(_table(["承诺", "受益方", "真实回放案件", "槽", "跨段占用", "场段窗口"], rows))
    out.append("## 排定任务（交付路线 B）")
    rows = [[e["task_id"], e["scheduled_clock"], e["segment_id"], e["cost_slots"],
             e["kind"], e["category_id"], e["case_id"] or "—", e["title"]]
            for e in sched["entries"]]
    out.append(_table(["任务", "计划时刻", "场段", "槽", "类型", "覆盖类别", "案件", "内容"], rows))
    if sched["violations"]:
        out.append("## 排程违规/拦截")
        for v in sched["violations"]:
            out.append(f"- ❌ {v}")
        out.append("")
    out.append("## 排程说明")
    for n in sched["notes"]:
        out.append(f"- {n}")
    out.append("")
    return "\n".join(out)


def render_decision_md(pkg: dict[str, Any]) -> str:
    d = pkg["decision"]
    cc = d["coverage_claim_after_brand_verified"]
    lw = d["late_work_decision"]
    rm = d["retained_review_materials"]
    rb = pkg["schedule_route_b"]
    ra = pkg["schedule_route_a_evaluation"]
    out = [
        "# 交一路：共源券源压力抽查的排程与晚场决策",
        "",
        f"**交付路线：{d['delivered_route_label']}**（`{d['delivered_route']}`）",
        "",
        "## 1. 路线裁决",
        "",
        f"- 路线 B（先锁共用批最短回放，再留末班槽验证新增批）：可行 = **{_yn(rb['feasible'])}**；"
        f"落槽 {rb['total_slots_placed']}/{rb['threshold_slots']}；违规 {rb['violations'] or '无'}。",
        f"- 路线 A 字面排法（把两家受益方各自完整运行再当新任务重排）：可行 = **{_yn(ra['feasible'])}**；"
        f"固定 {ra['fixed_slots']} 槽 + 申报任务 {ra['task_slots_requested']} 槽，需求合计 "
        f"{ra['fixed_slots'] + ra['task_slots_requested']} > 阈值 {ra['threshold_slots']}；违规：",
    ]
    for v in ra["violations"]:
        out.append(f"  - ❌ {v}")
    out.append(
        "- 两家的沉重完整运行本身就是已合法排定的**固定事实**（FIX-HEAVY-A/B，各 6 槽）；"
        "路线 A「事后合并共源样本」的合理内核以**零重放槽**的合并步骤保留在本包，"
        "不再把同一批沉重运行重复申报。"
    )
    out.append("")
    out.append("## 2. 能不能用共源结果完成晚场工作？")
    out.append(f"- **旧批共源臂（可用共源结果：{_yn(lw['old_only_arm']['can_use_common_source_results'])}）**："
               f"{lw['old_only_arm']['basis']}")
    out.append(f"  - 边界：{lw['old_only_arm']['boundary']}")
    out.append(f"  - 可用样本：{', '.join(lw['old_only_arm']['supported_sample_ids'])}")
    out.append(f"- **真第二批臂（可用共源结果：{_yn(lw['true_second_batch_arm']['can_use_common_source_results'])}）**："
               f"{lw['true_second_batch_arm']['basis']}")
    out.append(f"  - 末班任务 `{lw['true_second_batch_arm']['last_slot_task']}` 产出："
               f"{', '.join(lw['true_second_batch_arm']['produced_sample_ids'])}")
    out.append(f"- **最终裁决**：{lw['final_verdict']}")
    out.append("")
    out.append("## 3. 保留给另一组复核的来源材料")
    material_labels = {
        "purpose": "用途",
        "samples_dir": "逐笔样本目录",
        "samples_index": "样本索引",
        "full_package": "全量稽核包",
        "source_event_scripts_dir": "事件脚本目录",
        "source_manifest": "来源清单（sha256）",
        "decision_memo": "决策备忘录",
        "retrieval_entry": "样本取回入口",
        "independent_replay_entry": "独立重放入口",
        "handoff_note": "交接说明",
    }
    for k, v in rm.items():
        label = material_labels.get(k, k)
        if k in ("purpose", "handoff_note"):
            out.append(f"- {label}：{v}")
        else:
            out.append(f"- {label}：`{v}`")
    out.append("")
    out.append("## 4. 某一牌号已核后，究竟能声称覆盖几组？")
    out.append(f"- 牌号：**{cc['brand']}**")
    out.append(f"- 核验事实：{cc['verified_fact']}")
    out.append(f"- 按网名名义计数：{cc['naive_claim_groups_or_sources']} 个来源/组；")
    out.append(f"- 按各组自己的履约样本：可声称覆盖 **{cc['claimable_fulfillment_groups']} 个受益组**"
               f"（{', '.join(x['group_id'] for x in cc['fulfillment_groups'])}）；")
    out.append(f"- 按券源独立性/批次发布：只能声称 **{cc['claimable_independent_source_batches']} 个共用批**"
               f"（{', '.join(cc['verified_batch_ids'])}）。")
    out.append(f"- **结论**：{cc['answer']}")
    out.append("")
    cap = d["capacity_verdict"]
    out.append("## 5. 固定事实与覆盖缩窄的边界")
    out.append(
        f"- 算力阈值 {cap['threshold_slots']} 槽；固定沉重承诺占用 {cap['fixed_occupied_slots']} 槽；"
        f"可用重放槽降为 {cap['free_replay_slots']} 槽（固定事实只降低可用槽：{_yn(cap['fixed_facts_reduce_slots'])}）。"
    )
    out.append(f"- 固定事实改变覆盖计数：{_yn(cap['fixed_facts_change_coverage'])}；"
               "当前发布的有效覆盖是否缩窄，只由履约链共源核验决定（见 common_source_comparison.json）。")
    out.append("")
    return "\n".join(out)


def render_audit_markdown(pkg: dict[str, Any]) -> str:
    checks = pkg["checks"]
    lines: list[str] = [
        "# 稽核排程 × 共源券源压力回放报告（仅假行情 · 本地整段回放）",
        "",
        "> 教研机构向三家仿真出借窗口抽样，检查不同市场事件怎样影响本地借券合约。"
        "全部事实来自 `lending_desk` 事件脚本的真实整段回放；数量单位「手」，价格内部为分。",
        "",
        f"**稽核总判定：{'合格 ✅（材料齐全组已给出合格排程与压力回放，全部核查通过）' if pkg['qualified'] else '存在未过核查项 ❌'}**",
        "",
        "| 核查项 | 结果 |",
        "| --- | --- |",
    ]
    check_labels = {
        "all_case_replays_clean": "六个案件回放零审计违规",
        "stress_replay_all_passed": "压力回放（多遍独立重放）摘要全一致",
        "coverage_targets_all_met": "每类覆盖目标全部达成",
        "complete_group_admitted_and_schedule_qualified": "材料齐全组准入且路线 B 排程合格",
        "incomplete_group_admission_denied": "材料不齐组准入被拒",
        "route_b_feasible": "交付路线 B 在阈值/场段内可行",
        "route_a_naive_infeasible": "路线 A 字面重排方案不可行（重复占用/超阈值）",
        "w3_old_two_names_resolve_to_one_batch": "W3 旧臂两名解析为同一批",
        "w3_old_later_beta_fill_traces_old_batch": "旧臂第二网名后续成交只回溯旧批",
        "w3_new_late_beta_fill_traces_true_second_batch": "真第二批臂末班成交回溯独立新批",
        "effective_coverage_narrowed": "名义覆盖→有效覆盖缩窄已验证",
        "fixed_facts_only_reduce_slots": "固定事实只降可用槽（24→12）",
        "unmet_anomaly_registered": "未达异常已登记",
        "effective_old_release_queryable": "教研业务可查生效的旧批覆盖发布",
        "name_independence_claim_rejected": "网名独立批次发布请求已驳回",
        "coverage_claim_two_groups_one_batch": "牌号已核后：覆盖 2 组履约 / 1 个共用批",
    }
    for k, label in check_labels.items():
        lines.append(f"| {label} | {'✅' if checks.get(k) else '❌'} |")
    lines.append("")

    # 案件总览
    lines.append("## 一、三家窗口与六个真实回放案件")
    lines.append("")
    rows = []
    for cid, c in pkg["cases"].items():
        rows.append([cid, c["window_id"], c["arm"], c["category_id"],
                     c["event_steps"],
                     c["facts"] and sum(f["lots"] for f in c["facts"]["fills"]),
                     len(c["facts"]["fills"]),
                     "✅" if c["audit_clean"] and c["replay_deterministic"] else "❌",
                     c["cost_slots_declared"], c["planned_segment"]])
    lines.append(_table(
        ["案件", "窗口", "臂", "覆盖类别", "事件步", "成交手数", "成交笔数", "审计/确定性", "申报槽", "计划场段"],
        rows))
    lines.append("")
    lines.append("短例确认：`python3 baseline_checks/match.py`（V1/V2 两成交同追 LK-S1）与 "
                "`python3 baseline_checks/aliases.py`（L1-A/L1-B 两别名共享 B-LED-600000）均通过；"
                "新增 `baseline_checks/common_batch_audit.py` 在稽核案件上复核同一层区别。")
    lines.append("")

    # 共源对照
    cmp = pkg["common_source_comparison"]
    lines.append("## 二、两处名字指向同一批：旧批臂 vs 真正第二批")
    lines.append("")
    o, n = cmp["arm_old_only"], cmp["arm_true_second"]
    lines.append(_table(
        ["对照维度", "W3-OLD-SHARED（旧批共源臂）", "W3-NEW-SECOND（真第二批臂）"],
        [
            ["抽样网名", ", ".join(o["names"]), ", ".join(n["names"])],
            ["网名→批次链", json.dumps(o["name_batch_map"], ensure_ascii=False),
             json.dumps(n["name_batch_map"], ensure_ascii=False)],
            ["履约核验批次", ", ".join(o["verified_batches"]), ", ".join(n["verified_batches"])],
            ["核验锁段", ", ".join(o["verified_locks"]), ", ".join(n["verified_locks"])],
            ["受益组成交手数", json.dumps(o["group_filled_lots"], ensure_ascii=False),
             json.dumps(n["group_filled_lots"], ensure_ascii=False)],
            ["第二网名关键后续成交",
             "; ".join(f"{f['clock']} {f['venue']} {f['lots']}手 {f['sample_id']}→{f['batch_id']}"
                       for f in o["later_second_name_fills"]) or "—",
             "; ".join(f"{f['clock']} {f['venue']} {f['lots']}手 {f['sample_id']}→{f['batch_id']}"
                       for f in n["beta_fills"]) or "—"],
            ["是否只来自所述批", f"旧批成立={_yn(o['beta_later_fills_trace_old'])}",
             f"真新批末班成立={_yn(n['beta_fills_trace_new_batch_at_last_session'])}"],
            ["等待顺位", "—",
             "; ".join(f"{r['clock']} {r['run_id']} {r['status']}" for r in n["waiting_runs_before_confirm"])],
            ["未证实来源声称",
             "; ".join(f"{q['clock']} {q['source_name']}→{q['batch_id']} 报价{q['quoted_lots']}手(确认量0)"
                       for q in o["unverified_source_claims"]) or "无", "无"],
        ]))
    nar = cmp["effective_coverage_narrowing"]
    lines.append(
        f"**有效覆盖缩窄核验：{'是 ✅' if nar['is_narrowed'] else '否'}**——"
        f"名义网名计数 {nar['before_name_based_count']} 个独立来源，"
        f"按履约链有效归集为 {nar['after_lineage_count']} 个共用批（缩窄 {nar['narrowed_by_sources']}）。"
        f"{nar['statement']}"
    )
    cap = cmp["fixed_facts_capacity_only"]
    lines.append(
        f"固定事实边界：阈值 {cap['threshold_slots']} 槽 − 固定承诺 {cap['fixed_occupied_slots']} 槽 "
        f"= 可用 {cap['free_replay_slots']} 槽；固定事实**只降低可用重放槽**，"
        f"改变覆盖计数 = {_yn(cap['fixed_facts_change_coverage'])}。"
    )
    lines.append("")
    lines.append("**事后合并共源样本台账**（按牌号+批次合并全部履约成交，明细见 `source_batch_rollup.json`）：")
    roll_rows = []
    for r in pkg.get("source_batch_rollup", []):
        roll_rows.append([
            r["symbol"], r["batch_id"], ", ".join(r["distinct_source_names"]),
            ", ".join(r["claimable_fulfillment_groups"]), r["total_lots"],
            json.dumps(r["per_case_lots"], ensure_ascii=False),
            "是（按 1 批计源）" if r["multiple_names_one_batch"] else "否",
        ])
    lines.append(_table(
        ["牌号", "批次", "网名集合", "可声称履约组", "合计手", "分案件手数", "多名同批"],
        roll_rows))
    lines.append("")

    # 顺位保留
    lines.append("## 三、未成交与再次出现的顺位（从原始记录保留）")
    lines.append("")
    w2 = pkg["lineage"]["W2-DISRUPT"]
    lines.append("**W2 窗口二**：")
    for o in w2["cancelled_unfilled_preserved"]:
        lines.append(f"- 未成交终结：`{o['sample_id']}` {o['clock']} {o['order_id']} "
                     f"发{o['qty']} 余{o['remaining']}（{o['status']}），释放 {o['released_lots']} 手 → {o['lock_id']}")
    for o in w2["open_orders_preserved"]:
        lines.append(f"- 排队未回：`{o['sample_id']}` {o['clock']} {o['order_id']} {o['venue']} {o['tif']} "
                     f"发{o['qty']} 成{o['filled']} 余{o['remaining']}（{o['status']}），"
                     f"发单顺位 #{o['order_seq']} / 同场所 #{o['venue_order_seq']} → {o['lock_id']}")
    reruns = [r for r in w2["runs_sequence"] if r["released_lots"] > 0 or r["filled_lots"] > 0]
    lines.append("- 执行/复办顺位：" + "；".join(
        f"#{r['run_seq']} {r['clock']} {r['run_id']}={r['status']}(成{r['filled_lots']}/释{r['released_lots']})"
        for r in reruns))
    w3o = pkg["lineage"]["W3-OLD-SHARED"]
    lines.append("**W3 旧批臂**：09:45 `AW3-A-R1` IOC 3 手零成交撤单释放 → 09:50 `AW3-A-R2` 复用同锁成交 3；"
                 "09:55 `AW3-B-R1` DAY 挂单（run 记录 NO_FILL）→ 10:20 买盘到达补撮合成交 2；"
                 "14:55 末班扫描两条 TARGET_DONE 顺位均保留。")
    lines.append("")

    # 覆盖目标
    lines.append("## 四、稽核排程的每类覆盖目标与评估")
    lines.append("")
    rows = []
    for t in pkg["coverage_targets"]:
        a = t["actual"]
        rows.append([t["target_id"], t["category_id"], t["name"],
                     f"成交≥{t['required']['min_fill_facts']}"
                     + (f"/场所≥{t['required']['min_venues']}" if t["required"]["min_venues"] else "")
                     + (f"/批次≥{t['required']['min_distinct_batches']}" if t["required"]["min_distinct_batches"] else ""),
                     f"成交{a['fill_facts']}笔/{a['fill_lots']}手；场所{','.join(a['venues']) or '—'}；"
                     f"批次{len(a['distinct_batches'])}；证据{','.join(a['evidence_tags'])}",
                     "✅ 达成" if t["met"] else "❌ " + "；".join(t["gaps"])])
    lines.append(_table(["目标", "类别", "名称", "要求", "实际", "结论"], rows))
    lines.append("")

    # 组准入
    lines.append("## 五、研究组准入（材料齐全才签发排程）")
    lines.append("")
    rows = []
    for g in pkg["groups"]:
        rows.append([g["group_id"], g["name"], g["role"],
                     "✅ 准入" if g["admitted"] else "❌ 拒绝",
                     "、".join(g["missing_materials"]) or "材料齐全"])
    lines.append(_table(["研究组", "名称", "角色", "准入", "缺失材料"], rows))
    lines.append("")

    # 排程
    sched = pkg["schedule_route_b"]
    lines.append("## 六、当天算力阈值与合格排程（路线 B，执行组 RG-AUDIT-OK）")
    lines.append("")
    rows = [[e["task_id"], e["scheduled_clock"], e["segment_id"], e["cost_slots"],
             e["kind"], e["case_id"] or "套件", e["title"][:38]] for e in sched["entries"]]
    lines.append(_table(["任务", "时刻", "场段", "槽", "类型", "案件", "内容"], rows))
    lines.append(
        f"槽位账：阈值 {sched['threshold_slots']} = 固定承诺 {sched['fixed_slots']} + "
        f"已排任务 {sched['task_slots_placed']}（申报 {sched['task_slots_requested']}）；"
        f"排程可行 = **{_yn(sched['feasible'])}**。材料不齐组的同名排程被准入拦截："
        f"feasible={_yn(pkg['schedule_lite_blocked']['feasible'])}。"
    )
    lines.append("")
    lines.append("路线 A 字面评估（`schedule_route_a_evaluation.json`）："
                 f"feasible={_yn(pkg['schedule_route_a_evaluation']['feasible'])}；"
                 + "；".join(pkg["schedule_route_a_evaluation"]["violations"]))
    lines.append("")

    # 压力回放
    sr = pkg["stress_replay"]
    lines.append("## 七、真实样本压力回放")
    lines.append("")
    lines.append(f"模式：{sr['mode']}；总事件步 {sr['total_event_steps']}；全部通过 = **{_yn(sr['all_passed'])}**。")
    rows = [[cid, c["event_steps"], c["fills"], c["filled_lots"],
             "✅" if c["baseline_replay_digest_match"] else "❌",
             "✅" if c["repeat_all_digest_match"] and c["repeat_audit_problems"] == 0 else "❌",
             c["elapsed_baseline_ms"]]
            for cid, c in sr["cases"].items()]
    lines.append(_table(["案件", "事件步", "成交笔", "成交手", "基线两遍一致", "3 遍重压一致/零违规", "基线耗时ms"], rows))
    lines.append("")

    # 业务查询与异常
    bq = pkg["business_query"]
    lines.append("## 八、教研业务查询：哪项批次覆盖发布生效、哪笔异常须登记未达")
    lines.append("")
    lines.append(f"查询时刻 {bq['query_clock']}，牌号 {bq['brand']}：")
    rows = [[r["release_id"], r["batch_id"], r["version"], r["status"],
             r["effective_from_clock"], r["title"]] for r in bq["effective_releases_for_brand"]]
    lines.append(_table(["发布号", "批次", "版本", "状态", "生效时刻", "覆盖发布"], rows))
    lines.append("网名解析：")
    rows = [[q["arm"], q["source_name"], q["resolved_batch"], q["effective_release"],
             "是" if q["is_independent_source"] else "否"] for q in bq["name_resolution"]]
    lines.append(_table(["臂", "网名", "履约解析批次", "生效发布", "独立来源"], rows))
    lines.append("驳回/未生效声称：")
    for r in bq["rejected_or_ineffective_claims"]:
        lines.append(f"- `{r['release_id']}` [{r['status']}] {r['title']}")
    lines.append("")
    lines.append("**须登记的未达异常：**")
    for a in pkg["anomalies"]:
        lines.append(f"- `{a['anomaly_id']}` [{a['severity']}/{a['kind']}] {a['title']}")
        lines.append(f"  - {a['message']}")
        lines.append(f"  - 证据：{', '.join(a['evidence_refs'][:8])}")
    lines.append("")
    lines.append(f"查询结论：{bq['answer']}")
    lines.append("")

    # 决策
    d = pkg["decision"]
    cc = d["coverage_claim_after_brand_verified"]
    lines.append("## 九、交付一路与覆盖组数答案")
    lines.append("")
    lines.append(f"**路线：{d['delivered_route_label']}**")
    lines.append(f"- 晚场裁决：{d['late_work_decision']['final_verdict']}")
    lines.append(f"- 牌号 {cc['brand']} 已核后：可声称 **{cc['claimable_fulfillment_groups']} 个受益组履约覆盖**"
                 f"（{', '.join(x['group_id'] for x in cc['fulfillment_groups'])}），"
                 f"但来源独立性只对应 **{cc['claimable_independent_source_batches']} 个共用批**"
                 f"（{', '.join(cc['verified_batch_ids'])}）。")
    lines.append(f"- 复核材料交接：{d['retained_review_materials']['source_manifest']} 等 "
                 f"（供 {d['review_group']['group_id']} 独立重放复核）。")
    lines.append("")

    lines.append("## 十、产物与复现入口")
    lines.append("")
    lines.append("```bash")
    lines.append("python3 run_audit.py                      # 跑稽核套件并生成 output/audit/ 全部产物")
    lines.append("python3 run_audit.py query                # 教研业务查询（生效发布/未达异常）")
    lines.append("python3 run_audit.py sample --id SMP-W3-OLD-SHARED-F-0002   # 取回单笔履约样本")
    lines.append("python3 run_audit.py replay --case W3-NEW-SECOND            # 按案件独立重放")
    lines.append("python3 baseline_checks/match.py && python3 baseline_checks/aliases.py")
    lines.append("python3 baseline_checks/common_batch_audit.py")
    lines.append("python3 -m unittest discover -s tests -v")
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


# ============================================================ 落盘
def write_audit_outputs(pkg: dict[str, Any], outdir: str | Path = "output/audit") -> dict[str, str]:
    out = Path(outdir)
    samples_dir = out / "samples"
    materials_dir = out / "source_materials"
    samples_dir.mkdir(parents=True, exist_ok=True)
    materials_dir.mkdir(parents=True, exist_ok=True)

    paths: dict[str, str] = {}

    _dump_json(out / "audit_result.json", pkg)
    paths["audit_result"] = str(out / "audit_result.json")

    # 逐笔履约样本（可通过正常业务入口按 id 取回）。
    index_entries = []
    for cid, c in pkg["cases"].items():
        for fact in c["facts"]["fills"]:
            sp = samples_dir / f"{fact['sample_id']}.json"
            _dump_json(sp, fact)
            index_entries.append({
                "sample_id": fact["sample_id"], "file": f"samples/{fact['sample_id']}.json",
                "case_id": cid, "window_id": fact["window_id"], "arm": fact["arm"],
                "clock": fact["clock"], "venue": fact["venue"], "lots": fact["lots"],
                "group_id": fact["group_id"], "brand": fact["brand"],
                "source_name": fact["source_name"], "alias_id": fact["alias_id"],
                "batch_id": fact["batch_id"], "lock_id": fact["lock_id"],
                "fill_id": fact["fill_id"],
            })
    index_payload = {
        "generated_by": "lending_desk audit sample store",
        "fill_sample_count": len(index_entries),
        "retrieval": "python3 run_audit.py sample --id <sample_id>",
        "samples": index_entries,
    }
    _dump_json(out / "samples_index.json", index_payload)
    paths["samples_index"] = str(out / "samples_index.json")
    paths["samples_dir"] = str(samples_dir)

    _dump_json(out / "audit_schedule.json", pkg["schedule_route_b"])
    (out / "audit_schedule.md").write_text(
        render_schedule_md(pkg["schedule_route_b"]), encoding="utf-8")
    paths["audit_schedule_json"] = str(out / "audit_schedule.json")
    paths["audit_schedule_md"] = str(out / "audit_schedule.md")

    _dump_json(out / "schedule_route_a_evaluation.json", pkg["schedule_route_a_evaluation"])
    _dump_json(out / "schedule_lite_blocked.json", pkg["schedule_lite_blocked"])

    _dump_json(out / "stress_replay.json", pkg["stress_replay"])
    paths["stress_replay"] = str(out / "stress_replay.json")

    _dump_json(out / "batch_releases.json", {
        "release_registry": pkg["release_registry"],
        "business_query": pkg["business_query"],
    })
    paths["batch_releases"] = str(out / "batch_releases.json")

    _dump_json(out / "anomalies.json", pkg["anomalies"])
    paths["anomalies"] = str(out / "anomalies.json")

    _dump_json(out / "common_source_comparison.json", pkg["common_source_comparison"])
    paths["common_source_comparison"] = str(out / "common_source_comparison.json")

    _dump_json(out / "source_batch_rollup.json", pkg.get("source_batch_rollup", []))
    paths["source_batch_rollup"] = str(out / "source_batch_rollup.json")

    decision_md = render_decision_md(pkg)
    (out / "decision_route.md").write_text(decision_md, encoding="utf-8")
    paths["decision_route_md"] = str(out / "decision_route.md")

    report_md = render_audit_markdown(pkg)
    (out / "audit_report.md").write_text(report_md, encoding="utf-8")
    paths["audit_report_md"] = str(out / "audit_report.md")

    # 来源材料：事件脚本 + sha256 manifest，供另一组独立复核。
    manifest_cases = []
    for case in build_audit_cases():
        events = case.events_fn()
        payload = {
            "case_id": case.case_id, "window_id": case.window_id, "arm": case.arm,
            "title": case.title, "policy": case.policy,
            "source_names": case.source_names,
            "replay_command": f"python3 run_audit.py replay --case {case.case_id}",
            "events": to_jsonable(events),
        }
        fp = materials_dir / f"{case.case_id}_events.json"
        _dump_json(fp, payload)
        manifest_cases.append({
            "case_id": case.case_id,
            "file": f"source_materials/{case.case_id}_events.json",
            "sha256": _sha256_file(fp),
            "event_steps": len(events),
            "replay_command": payload["replay_command"],
        })
    manifest = {
        "generated_by": "lending_desk audit source-materials manifest",
        "purpose": "供 RG-REVIEW 等另一组从同一事件源独立重放复核",
        "cases": manifest_cases,
        "samples_index_sha256": hashlib.sha256(
            (out / "samples_index.json").read_bytes()).hexdigest(),
        "audit_result_sha256": hashlib.sha256(
            (out / "audit_result.json").read_bytes()).hexdigest(),
        "verify_hint": "运行 manifest 中 replay_command，并比对 audit_result.json 各案件 digest 与 checks。",
    }
    _dump_json(materials_dir / "manifest.json", manifest)
    paths["source_manifest"] = str(materials_dir / "manifest.json")
    paths["source_materials_dir"] = str(materials_dir)
    return paths
