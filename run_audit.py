#!/usr/bin/env python3
"""稽核排程业务入口：跑共源对照压力回放，生成可取回样本与合格排程。

用法：
    python3 run_audit.py                      # 构建稽核包并写出 output/audit/ 全部产物
    python3 run_audit.py --outdir DIR          # 指定产物目录
    python3 run_audit.py query                 # 教研业务查询：生效批次发布 + 须登记未达异常
    python3 run_audit.py sample --id SMP-W3-OLD-SHARED-F-0002
    python3 run_audit.py replay --case W3-NEW-SECOND
    python3 run_audit.py list-cases

退出码非 0 当且仅当稽核总判定不合格（回放违规、排程不可行、关键共源结论不成立等）。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from lending_desk.audit import (  # noqa: E402
    build_audit_package, run_audit_suite, run_case,
)
from lending_desk.audit_scenarios import build_audit_cases  # noqa: E402
from lending_desk.model import clock  # noqa: E402

DEFAULT_OUTDIR = ROOT / "output" / "audit"


def _print_console_summary(pkg: dict) -> None:
    print("=" * 84)
    print("稽核排程 × 共源券源压力回放 —— 仅假行情 · 本地整段回放")
    print("=" * 84)
    print(f"总判定：{'合格 ✅' if pkg['qualified'] else '不合格 ❌'}")
    print(f"算力阈值 {pkg['day_replay_slot_threshold']} 槽；"
          f"固定沉重承诺 {pkg['schedule_route_b']['fixed_slots']} 槽；"
          f"路线 B 落槽 {pkg['schedule_route_b']['total_slots_placed']}；"
          f"排程可行={'是' if pkg['schedule_route_b']['feasible'] else '否'}")
    print("\n■ 案件回放 / 压力重复")
    for cid, c in pkg["cases"].items():
        sr = pkg["stress_replay"]["cases"][cid]
        print(f"  {cid:18s} 步{c['event_steps']:>2} 成交{len(c['facts']['fills'])}笔/"
              f"{sum(f['lots'] for f in c['facts']['fills'])}手 "
              f"审计{'干净' if c['audit_clean'] else '违规'} "
              f"基线一致={'是' if c['replay_deterministic'] else '否'} "
              f"重压{sr['stress_repeats']}遍一致={'是' if sr['repeat_all_digest_match'] else '否'}")
    cmp = pkg["common_source_comparison"]
    nar = cmp["effective_coverage_narrowing"]
    print("\n■ 共源对照（牌号 600103.SH）")
    print(f"  旧批臂网名 {cmp['arm_old_only']['names']} -> 批次 {cmp['arm_old_only']['verified_batches']} "
          f"（第二网名后续成交回溯旧批={cmp['arm_old_only']['beta_later_fills_trace_old']}）")
    print(f"  真二批臂网名 {cmp['arm_true_second']['names']} -> 批次 {cmp['arm_true_second']['verified_batches']} "
          f"（末班新批成立={cmp['arm_true_second']['beta_fills_trace_new_batch_at_last_session']}）")
    print(f"  有效覆盖缩窄：{nar['before_name_based_count']} 名义源 -> {nar['after_lineage_count']} 有效批"
          f"（narrowed={nar['is_narrowed']}）")
    print("\n■ 覆盖目标")
    for t in pkg["coverage_targets"]:
        print(f"  {t['target_id']} {t['category_id']}: {'达成 ✅' if t['met'] else '未达 ❌ ' + '；'.join(t['gaps'])}")
    print("\n■ 组准入")
    for g in pkg["groups"]:
        print(f"  {g['group_id']:18s} {g['role']:9s} {'准入 ✅' if g['admitted'] else '拒绝 ❌ 缺：' + '、'.join(g['missing_materials'])}")
    print("\n■ 业务查询 / 异常")
    bq = pkg["business_query"]
    for r in bq["effective_releases_for_brand"]:
        print(f"  生效发布 {r['release_id']} -> {r['batch_id']}（{r['effective_from_clock']} 起）")
    for a in pkg["anomalies"]:
        print(f"  异常 {a['anomaly_id']} [{a['severity']}] {a['title']}")
    d = pkg["decision"]["coverage_claim_after_brand_verified"]
    print("\n■ 一路决策答案")
    print(f"  交付路线：{pkg['decision']['delivered_route_label']}")
    print(f"  牌号已核后可声称：{d['claimable_fulfillment_groups']} 个受益组履约覆盖 / "
          f"{d['claimable_independent_source_batches']} 个共用批来源覆盖")
    print("=" * 84)


def cmd_run(args: argparse.Namespace) -> int:
    outdir = Path(args.outdir)
    pkg = build_audit_package(outdir)
    _print_console_summary(pkg)
    paths = pkg.get("_artifact_paths", {})
    print(f"\n稽核产物已写出到 {outdir}:")
    for key in ("audit_report_md", "decision_route_md", "audit_result",
                "samples_index", "audit_schedule_md", "stress_replay",
                "batch_releases", "anomalies", "common_source_comparison",
                "source_manifest"):
        if key in paths:
            print(f"  - {key:24s} {paths[key]}")
    return 0 if pkg["qualified"] else 1


def cmd_query(args: argparse.Namespace) -> int:
    pkg = build_audit_package(None)
    bq = pkg["business_query"]
    if args.brand:
        bq = dict(bq)
        bq["effective_releases_for_brand"] = [
            r for r in bq["effective_releases_for_brand"] if r["brand"] == args.brand
        ]
    print(json.dumps(bq, ensure_ascii=False, indent=2, default=str))
    return 0


def cmd_sample(args: argparse.Namespace) -> int:
    sample_file = Path(args.outdir) / "samples" / f"{args.id}.json"
    if not sample_file.exists():
        # 也允许直接给路径或在默认目录找。
        alt = DEFAULT_OUTDIR / "samples" / f"{args.id}.json"
        if alt.exists():
            sample_file = alt
        else:
            print(f"样本不存在: {args.id}（先运行 python3 run_audit.py 生成）", file=sys.stderr)
            return 2
    print(sample_file.read_text(encoding="utf-8"))
    return 0


def cmd_replay(args: argparse.Namespace) -> int:
    cases = {c.case_id: c for c in build_audit_cases()}
    if args.case not in cases:
        print(f"未知案件 {args.case}；可选：{', '.join(cases)}", file=sys.stderr)
        return 2
    cr = run_case(cases[args.case])
    eng = cr.engine
    print(f"案件 {cr.case.case_id} · {cr.case.title}")
    print(f"事件步 {len(cr.case.events_fn())} | 审计违规 {len(eng.violations) + len(cr.audit_problems)} "
          f"| 基线两遍一致 {cr.replay_match} | 压力 {cr.stress['repeats']} 遍一致 {cr.stress['repeat_all_digest_match']}")
    print("成交：")
    for f in eng.desk.fills:
        print(f"  {f.fill_id} @{clock(f.ts)} {f.venue} {f.price_cents/100:.2f} {f.lots}手 "
              f"{f.target_id} <- {f.lock_id} / {f.alias_id} / {f.batch_id}")
    print("委托（非全成/关键顺位）：")
    for o in eng.desk.orders.values():
        print(f"  {o.order_id} @{clock(o.created_ts)} {o.venue} {o.tif} 发{o.qty} "
              f"成{o.filled} 余{o.remaining} {o.status.value} -> {o.lock_id}")
    ok = (not eng.violations and not cr.audit_problems and cr.replay_match
          and cr.stress["repeat_all_digest_match"] and cr.stress["repeat_audit_problems"] == 0)
    print("回放核验：" + ("通过 ✅" if ok else "失败 ❌"))
    return 0 if ok else 1


def cmd_list_cases(_args: argparse.Namespace) -> int:
    for c in build_audit_cases():
        print(f"{c.case_id:18s} [{c.window_id}/{c.arm}] {c.title}（申报 {c.cost_slots} 槽，计划 {c.planned_segment}）")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="稽核排程与共源券源压力回放业务入口")
    parser.add_argument("--outdir", default=str(DEFAULT_OUTDIR), help="产物目录（默认 output/audit）")
    sub = parser.add_subparsers(dest="command")

    p_run = sub.add_parser("run", help="构建稽核包并写出产物（默认命令）")
    p_run.set_defaults(func=cmd_run)

    p_q = sub.add_parser("query", help="教研业务查询：生效批次发布与未达异常")
    p_q.add_argument("--brand", default=None, help="按牌号过滤，如 600103.SH")
    p_q.set_defaults(func=cmd_query)

    p_s = sub.add_parser("sample", help="按 sample_id 取回单笔履约样本 JSON")
    p_s.add_argument("--id", required=True)
    p_s.set_defaults(func=cmd_sample)

    p_r = sub.add_parser("replay", help="按案件 id 独立回放并打印链上事实")
    p_r.add_argument("--case", required=True)
    p_r.set_defaults(func=cmd_replay)

    p_l = sub.add_parser("list-cases", help="列出稽核案件")
    p_l.set_defaults(func=cmd_list_cases)

    args = parser.parse_args(argv)
    if not args.command:
        args.func = cmd_run
        return cmd_run(args)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
