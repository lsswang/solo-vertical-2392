"""稽核排程层断言：共源识别、样本顺位、覆盖目标、组准入、算力槽排程、
发布/异常台账、路线决策与产物/CLI 入口（纯标准库）。

运行：
    python3 -m unittest discover -s tests -v
    python3 run_audit.py
"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lending_desk.audit import (  # noqa: E402
    BENEFICIARY_A, BENEFICIARY_B, BATCH_NEW, BATCH_OLD, BRAND_600103,
    DAY_REPLAY_SLOT_THRESHOLD, EXEC_GROUP_ID, INCOMPLETE_GROUP_ID,
    REVIEW_GROUP_ID, AuditSampleStore, build_audit_package, build_package,
    plan_route, run_audit_suite, route_b_tasks, route_a_naive_tasks,
    default_groups, ROUTE_B, ROUTE_A_NAIVE,
)
from lending_desk.audit_report import write_audit_outputs  # noqa: E402
import run_audit  # noqa: E402


class AuditPackageFixture(unittest.TestCase):
    """共享一份真实回放套件与稽核包（setUpClass 只跑一次）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.suite = run_audit_suite()
        cls.pkg = build_package(cls.suite)
        cls.store = AuditSampleStore(cls.suite)


class TestAuditCasesRealReplays(AuditPackageFixture):
    def test_all_six_cases_clean_deterministic_and_stress(self):
        self.assertTrue(self.suite.all_clean)
        for cid, cr in self.suite.runs.items():
            self.assertEqual(cr.engine.violations, [], msg=cid)
            self.assertEqual(cr.audit_problems, [], msg=cid)
            self.assertTrue(cr.replay_match, msg=cid)
            self.assertTrue(cr.stress["repeat_all_digest_match"], msg=cid)
            self.assertEqual(cr.stress["repeat_audit_problems"], 0, msg=cid)

    def test_w1_two_venue_fills_trace_one_lock(self):
        eng = self.suite.runs["W1-SPLIT"].engine
        self.assertEqual([(f.venue, f.lots) for f in eng.desk.fills],
                         [("V1", 2), ("V2", 2)])
        self.assertEqual({f.lock_id for f in eng.desk.fills}, {"LK-AW1"})
        self.assertEqual({f.batch_id for f in eng.desk.fills}, {"B-AUD-600101"})

    def test_w2_preserves_unfilled_terminal_rerun_and_queue(self):
        eng = self.suite.runs["W2-DISRUPT"].engine
        orders = {o.order_id: o for o in eng.desk.orders.values()}
        first = orders["O-0001"]
        self.assertEqual((first.status.value, first.qty, first.filled, first.remaining),
                         ("CANCELLED", 6, 3, 3))
        queued = orders["O-0003"]
        self.assertTrue(queued.is_open)
        self.assertEqual((queued.tif, queued.qty, queued.filled, queued.remaining),
                         ("DAY", 2, 1, 1))
        # 复办线两笔成交都复用同一释放锁段 LK-AW2-R
        rerun_fills = [f for f in eng.desk.fills if f.lock_id == "LK-AW2-R"]
        self.assertEqual([f.lots for f in rerun_fills], [3, 3])
        runs = {r.run_id: r for r in eng.desk.runs}
        self.assertEqual(runs["AW2-RUN1"].released_lots, 3)
        self.assertEqual(runs["AW2-RERUN-1"].status, "FILLED")

    def test_w3_old_arm_two_names_share_one_batch_and_later_beta_traces_old(self):
        summ = self.store.lineage_summary("W3-OLD-SHARED")
        self.assertEqual(summ["names"], ["NAME-ALPHA", "NAME-BETA"])
        self.assertEqual(summ["verified_batches"], [BATCH_OLD])
        self.assertEqual(summ["name_batch_map"], {
            "NAME-ALPHA": [BATCH_OLD], "NAME-BETA": [BATCH_OLD],
        })
        beta_later = summ["later_second_name_fills"]
        self.assertEqual(len(beta_later), 1)
        key = beta_later[0]
        self.assertEqual((key["sample_id"], key["clock"], key["venue"], key["lots"]),
                         ("SMP-W3-OLD-SHARED-F-0002", "10:20:00", "V1", 2))
        self.assertEqual((key["lock_id"], key["batch_id"]),
                         ("LK-AW3-B", BATCH_OLD))
        self.assertTrue(
            self.pkg["common_source_comparison"]["arm_old_only"][
                "beta_later_fills_trace_old"]
        )
        # 14:50 的新批说法只是报价声称，确认量 0
        claims = summ["source_claims_unverified"]
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0]["batch_id"], "B-AUD-600103-NEW-CLAIM")
        self.assertFalse(claims[0]["verified_by_confirm"])
        # 两个受益组各自独立锁段与成交
        self.assertEqual(summ["group_filled_lots"],
                         {BENEFICIARY_A: 3, BENEFICIARY_B: 2})

    def test_w3_new_arm_true_second_batch_only_at_last_session(self):
        summ = self.store.lineage_summary("W3-NEW-SECOND")
        self.assertEqual(set(summ["verified_batches"]), {BATCH_OLD, BATCH_NEW})
        beta = [f for f in self.store.fills
                if f["case_id"] == "W3-NEW-SECOND" and f["source_name"] == "NAME-BETA"]
        self.assertEqual(len(beta), 2)
        self.assertEqual({f["batch_id"] for f in beta}, {BATCH_NEW})
        self.assertTrue(all(f["clock"] == "14:55:00" for f in beta))
        self.assertEqual({f["venue"] for f in beta}, {"V1", "V2"})
        waiting = self.pkg["common_source_comparison"]["arm_true_second"][
            "waiting_runs_before_confirm"]
        self.assertEqual(waiting, [
            {"run_seq": 3, "run_id": "AW3N-B-WAIT1", "clock": "10:00:00",
             "target_id": "T-AW3N-B", "status": "NO_LOCK",
             "filled_lots": 0, "released_lots": 0},
            {"run_seq": 4, "run_id": "AW3N-B-WAIT2", "clock": "13:30:00",
             "target_id": "T-AW3N-B", "status": "NO_LOCK",
             "filled_lots": 0, "released_lots": 0},
        ])


class TestSampleStoreRetrieval(AuditPackageFixture):
    def test_fill_sample_carries_full_chain_and_is_retrievable(self):
        fact = self.store.get_sample("SMP-W3-OLD-SHARED-F-0002")
        self.assertEqual(fact["fact_type"], "FILL")
        for key in ("fill_id", "order_id", "lock_id", "commitment_id", "lender_id",
                   "alias_id", "source_name", "batch_id", "venue", "clock",
                   "lots", "client_id", "trace_chain", "retrieval"):
            self.assertIn(key, fact)
        self.assertEqual(fact["trace_chain"][-3:],
                         ["L-AUD-SRC", "L-AUD-B", "B-AUD-600103-OLD"])
        with self.assertRaises(KeyError):
            self.store.get_sample("SMP-DOES-NOT-EXIST")

    def test_sample_counts(self):
        # 2+3+2+3+4+2 = 16 笔履约成交样本
        self.assertEqual(len(self.store.fills), 16)
        self.assertEqual(len([s for s in self.store.sample_ids()
                               if s.startswith("SMP-") and "-F-" in s]), 16)


class TestCoverageTargetsAndAdmission(AuditPackageFixture):
    def test_every_category_target_met_with_evidence(self):
        rows = {t["target_id"]: t for t in self.pkg["coverage_targets"]}
        self.assertTrue(all(t["met"] for t in self.pkg["coverage_targets"]),
                        msg=[t["gaps"] for t in self.pkg["coverage_targets"] if not t["met"]])
        source = rows["TGT-SOURCE"]
        self.assertIn("shared_name_dedup", source["actual"]["evidence_tags"])
        self.assertIn("second_batch_arm", source["actual"]["evidence_tags"])
        disrupt = rows["TGT-DISRUPT"]
        for tag in ("unfilled_terminal", "released_rerun", "open_queue"):
            self.assertIn(tag, disrupt["actual"]["evidence_tags"])
        split = rows["TGT-SPLIT"]
        self.assertEqual(split["actual"]["venues"], ["V1", "V2"])

    def test_group_admission(self):
        groups = {g["group_id"]: g for g in self.pkg["groups"]}
        self.assertTrue(groups[EXEC_GROUP_ID]["admitted"])
        self.assertTrue(groups[REVIEW_GROUP_ID]["admitted"])
        lite = groups[INCOMPLETE_GROUP_ID]
        self.assertFalse(lite["admitted"])
        self.assertIn("sample_access_approval", lite["missing_materials"])
        self.assertIn("replay_environment_attestation", lite["missing_materials"])


class TestCommonSourceComparison(AuditPackageFixture):
    def test_narrowing_and_capacity_only_effect(self):
        cmp = self.pkg["common_source_comparison"]
        nar = cmp["effective_coverage_narrowing"]
        self.assertTrue(nar["is_narrowed"])
        self.assertEqual((nar["before_name_based_count"], nar["after_lineage_count"]), (2, 1))
        cap = cmp["fixed_facts_capacity_only"]
        self.assertEqual(cap["threshold_slots"], DAY_REPLAY_SLOT_THRESHOLD)
        self.assertEqual(cap["fixed_occupied_slots"], 12)
        self.assertEqual(cap["free_replay_slots"], 12)
        self.assertTrue(cap["fixed_facts_reduce_slots"])
        self.assertFalse(cap["fixed_facts_change_coverage"])

    def test_all_checks_pass_and_package_qualified(self):
        self.assertTrue(self.pkg["qualified"], msg=[
            k for k, v in self.pkg["checks"].items() if not v])
        for key, value in self.pkg["checks"].items():
            self.assertTrue(value, msg=key)

    def test_source_batch_rollup_merges_two_names_into_one_batch(self):
        rollup = {(r["symbol"], r["batch_id"]): r for r in self.pkg["source_batch_rollup"]}
        old_row = rollup[(BRAND_600103, BATCH_OLD)]
        self.assertTrue(old_row["multiple_names_one_batch"])
        self.assertEqual(old_row["distinct_source_names"], ["NAME-ALPHA", "NAME-BETA"])
        self.assertEqual(old_row["source_independence_count"], 1)
        self.assertEqual(set(old_row["claimable_fulfillment_groups"]),
                         {BENEFICIARY_A, BENEFICIARY_B})
        # 跨两个对照臂的同批样本按 case 分列，不把反事实臂混为一条成交
        self.assertEqual(old_row["per_case_lots"],
                         {"W3-NEW-SECOND": 3, "W3-OLD-SHARED": 5})
        new_row = rollup[(BRAND_600103, BATCH_NEW)]
        self.assertEqual(new_row["distinct_source_names"], ["NAME-BETA"])
        self.assertEqual(new_row["total_lots"], 3)


class TestReleasesAndAnomalies(AuditPackageFixture):
    def test_business_query_effective_releases_and_name_resolution(self):
        bq = self.pkg["business_query"]
        ids = {r["release_id"] for r in bq["effective_releases_for_brand"]}
        self.assertEqual(ids, {"REL-600103-OLD-V1", "REL-600103-NEW-V1"})
        beta_old = next(q for q in bq["name_resolution"]
                        if q["arm"] == "W3-OLD-SHARED" and q["source_name"] == "NAME-BETA")
        self.assertEqual(beta_old["resolved_batch"], BATCH_OLD)
        self.assertFalse(beta_old["is_independent_source"])
        beta_new = next(q for q in bq["name_resolution"]
                        if q["arm"] == "W3-NEW-SECOND" and q["source_name"] == "NAME-BETA")
        self.assertEqual(beta_new["resolved_batch"], BATCH_NEW)
        self.assertTrue(beta_new["is_independent_source"])

    def test_unmet_anomaly_registered_and_claim_rejected(self):
        unmet = [a for a in self.pkg["anomalies"]
                 if a["severity"] == "MUST_REGISTER_UNMET"]
        self.assertEqual(len(unmet), 1)
        anm = unmet[0]
        self.assertEqual(anm["anomaly_id"], "ANM-001")
        self.assertIn("SMP-W3-OLD-SHARED-F-0002", anm["evidence_refs"])
        rejected = [r for r in self.pkg["release_registry"] if r["status"] == "REJECTED"]
        self.assertEqual([r["release_id"] for r in rejected],
                         ["REL-600103-BETA-INDEP-CLAIM"])
        self.assertEqual(rejected[0]["linked_anomaly"], "ANM-001")


class TestScheduler(AuditPackageFixture):
    def test_route_b_fits_threshold_and_segments_exactly(self):
        sched = self.pkg["schedule_route_b"]
        self.assertEqual(sched["route_id"], ROUTE_B)
        self.assertTrue(sched["feasible"], msg=sched["violations"])
        self.assertEqual(sched["threshold_slots"], 24)
        self.assertEqual(sched["fixed_slots"], 12)
        self.assertEqual(sched["task_slots_placed"], 12)
        self.assertEqual(sched["total_slots_placed"], 24)
        # 每个场段恰好满容（固定占用 + 任务）
        self.assertEqual(sched["segment_used"], sched["segment_capacity"])
        by_task = {e["task_id"]: e for e in sched["entries"]}
        self.assertEqual(by_task["TASK-W3-OLD-SHORT"]["segment_id"], "SEG-M2")
        self.assertEqual(by_task["TASK-W1-SPLIT"]["segment_id"], "SEG-LUNCH")
        self.assertEqual(by_task["TASK-W2-QUEUE"]["segment_id"], "SEG-A2")
        self.assertEqual(by_task["TASK-W3-NEW-LAST"]["segment_id"], "SEG-LAST")
        self.assertEqual(by_task["TASK-STRESS"]["segment_id"], "SEG-LAST")
        # 末班两场任务合计 6 槽 = LAST 容量
        last = [e for e in sched["entries"] if e["segment_id"] == "SEG-LAST"]
        self.assertEqual(sum(e["cost_slots"] for e in last), 6)

    def test_route_a_naive_is_infeasible_but_merge_retained(self):
        sched = self.pkg["schedule_route_a_evaluation"]
        self.assertEqual(sched["route_id"], ROUTE_A_NAIVE)
        self.assertFalse(sched["feasible"])
        joined = " | ".join(sched["violations"])
        self.assertIn("TASK-BEN-A-FULL", joined)
        self.assertIn("TASK-BEN-B-FULL", joined)
        self.assertIn("36 > 阈值 24", joined)
        decision_a = self.pkg["decision"]["route_a_evaluation"]
        self.assertTrue(decision_a["merge_afterward_retained_at_zero_slots"])

    def test_incomplete_group_schedule_blocked_by_admission(self):
        lite_sched = self.pkg["schedule_lite_blocked"]
        self.assertFalse(lite_sched["group_admitted"])
        self.assertFalse(lite_sched["feasible"])
        self.assertTrue(any("准入未通过" in v for v in lite_sched["violations"]))

    def test_planner_rejects_unknown_unplaceable_task(self):
        groups = {g.group_id: g for g in default_groups()}
        ok = groups[EXEC_GROUP_ID]
        sched = plan_route("TEST", ok, route_b_tasks())
        self.assertTrue(sched.feasible)
        # 把末班任务限制到一个无容量的早段会产生违规
        tasks = route_b_tasks()
        for t in tasks:
            if t.task_id == "TASK-W3-NEW-LAST":
                t.allowed_segments = ["SEG-M1"]
        sched2 = plan_route("TEST2", ok, tasks)
        self.assertFalse(sched2.feasible)
        self.assertTrue(any("TASK-W3-NEW-LAST" in v for v in sched2.violations))


class TestDecisionAnswer(AuditPackageFixture):
    def test_route_and_coverage_groups_answer(self):
        d = self.pkg["decision"]
        self.assertEqual(d["delivered_route"], ROUTE_B)
        cc = d["coverage_claim_after_brand_verified"]
        self.assertEqual(cc["brand"], BRAND_600103)
        self.assertEqual(cc["claimable_fulfillment_groups"], 2)
        self.assertEqual(cc["claimable_independent_source_batches"], 1)
        groups = {x["group_id"]: x for x in cc["fulfillment_groups"]}
        self.assertEqual(set(groups), {BENEFICIARY_A, BENEFICIARY_B})
        self.assertEqual(groups[BENEFICIARY_A]["filled_lots"], 3)
        self.assertEqual(groups[BENEFICIARY_B]["filled_lots"], 2)
        lw = d["late_work_decision"]
        self.assertTrue(lw["old_only_arm"]["can_use_common_source_results"])
        self.assertFalse(lw["true_second_batch_arm"]["can_use_common_source_results"])
        self.assertEqual(lw["true_second_batch_arm"]["last_slot_task"], "TASK-W3-NEW-LAST")
        self.assertEqual(d["review_group"]["group_id"], REVIEW_GROUP_ID)
        self.assertIn("source_materials/manifest.json",
                      d["retained_review_materials"]["source_manifest"])


class TestArtifactsAndCLI(unittest.TestCase):
    def test_write_outputs_roundtrip_and_cli_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp) / "audit"
            pkg = build_audit_package(tmp_path)
            self.assertTrue(pkg["qualified"])
            for name in ("audit_result.json", "samples_index.json", "audit_schedule.json",
                         "audit_schedule.md", "stress_replay.json", "batch_releases.json",
                         "anomalies.json", "common_source_comparison.json",
                         "decision_route.md", "audit_report.md",
                         "source_materials/manifest.json",
                         "source_materials/W3-OLD-SHARED_events.json"):
                self.assertTrue((tmp_path / name).exists(), msg=name)
            # 逐笔样本文件可按 id 取回且 JSON 合法
            sf = tmp_path / "samples" / "SMP-W3-OLD-SHARED-F-0002.json"
            fact = json.loads(sf.read_text(encoding="utf-8"))
            self.assertEqual(fact["batch_id"], BATCH_OLD)
            # manifest 中每个事件文件的 sha256 与实际一致
            manifest = json.loads((tmp_path / "source_materials" / "manifest.json").read_text())
            import hashlib
            for row in manifest["cases"]:
                fp = tmp_path / row["file"]
                self.assertEqual(hashlib.sha256(fp.read_bytes()).hexdigest(), row["sha256"])
            # CLI run 退出码 0
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = run_audit.main(["--outdir", str(tmp_path)])
            self.assertEqual(rc, 0)
            self.assertIn("总判定：合格", buf.getvalue())
            # CLI sample 取回
            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                rc2 = run_audit.main([
                    "--outdir", str(tmp_path), "sample",
                    "--id", "SMP-W3-NEW-SECOND-F-0003",
                ])
            self.assertEqual(rc2, 0)
            got = json.loads(buf2.getvalue())
            self.assertEqual((got["clock"], got["venue"], got["lots"], got["batch_id"]),
                             ("14:55:00", "V2", 1, BATCH_NEW))
            # CLI query 可输出 JSON
            buf3 = io.StringIO()
            with contextlib.redirect_stdout(buf3):
                rc3 = run_audit.main(["query", "--brand", BRAND_600103])
            self.assertEqual(rc3, 0)
            bq = json.loads(buf3.getvalue())
            self.assertTrue(any(r["release_id"] == "REL-600103-OLD-V1"
                                for r in bq["effective_releases_for_brand"]))

    def test_baseline_short_examples_pass(self):
        for script in ("match.py", "aliases.py", "common_batch_audit.py"):
            proc = subprocess.run(
                [sys.executable, str(ROOT / "baseline_checks" / script)],
                cwd=str(ROOT), capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(proc.returncode, 0, msg=f"{script}\n{proc.stderr}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
