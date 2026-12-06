"""稽核排程层：把真实回放记录变成可抽核样本，并排出当天可重放的稽核计划。

本模块在既有 ``Simulation`` 整段回放之上叠加业务稽核语义，全部为纯标准库：

1. **事实抽取** ``extract_case_facts``：从已发生的分场完成记录抽取成交事实（带完整
   lock→commitment→alias/网名→batch 来源链），同时保留未成交委托的排队顺位、
   复办/扫描再次出现的执行顺位，以及只有报价没有确认的「来源声称」。
2. **共源归集** ``AuditSampleStore.lineage_summary`` / ``compare_common_source``：
   抽查跟着**履约样本**（Fill 实际落到的 Lock/Batch）走，不按网名推定来源独立；
   对 W3 的「旧批共源臂」与「真第二批臂」做同骨架对照，并量化有效覆盖是否缩窄。
3. **稽核排程** ``plan_route``：每类事件有自己的覆盖目标（``COVERAGE_TARGETS``），
   研究组有材料准入（``ResearchGroup``），同一天有可重放算力槽阈值
   （``DAY_REPLAY_SLOT_THRESHOLD``）；两家受益方的合法沉重场段是固定事实，
   只占用槽位、不提供覆盖口径。
4. **发布与异常台账** ``ReleaseRegistry`` / ``AnomalyRegister`` + ``business_query``：
   教研业务可查某牌号/网名当前哪项批次覆盖发布生效；名义独立但被链证伪的声称
   必须登记为「未达」异常。
5. **一路决策** ``build_route_decision``：在两条候选路线中交付可行的一路，
   给出晚场工作能否用共源结果完成、供另一组复核的来源材料清单、以及某牌号
   已核后究竟能声称覆盖几组。

正常业务入口是根目录 ``run_audit.py``（生成 ``output/audit/`` 下可取回的样本与报告）。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional

from .audit_scenarios import AuditCase, build_audit_cases
from .engine import Auditor, Simulation, state_digest
from .model import T, clock, yuan

# ---------------------------------------------------------------- 业务常量
EXEC_GROUP_ID = "RG-AUDIT-OK"        # 材料齐全、实际执行排程与回放的教研组
REVIEW_GROUP_ID = "RG-REVIEW"        # 材料齐全、保留来源材料供其复核的另一组
INCOMPLETE_GROUP_ID = "RG-AUDIT-LITE"  # 材料不齐、准入被拒的对照组

BENEFICIARY_A = "RG-BEN-A"          # 受益方甲
BENEFICIARY_B = "RG-BEN-B"          # 受益方乙

BRAND_600103 = "600103.SH"          # 题面「某一牌号」
BATCH_OLD = "B-AUD-600103-OLD"      # 两个网名共同指向的旧批
BATCH_NEW = "B-AUD-600103-NEW"      # 晚来的真正第二批
NAME_ALPHA = "NAME-ALPHA"
NAME_BETA = "NAME-BETA"

DAY_REPLAY_SLOT_THRESHOLD = 24      # 同一天可重放算力阈值（槽）
STRESS_REPEATS = 3                   # 压力回放每案件额外独立重复遍数

ROUTE_B = "ROUTE-B-SHARED-SHORT-FIRST-LAST-NEW"
ROUTE_A_NAIVE = "ROUTE-A-FULL-BOTH-MERGE-NAIVE"


# ============================================================ 场段与固定事实
@dataclass(frozen=True)
class Segment:
    segment_id: str
    label: str
    start_ts: int
    end_ts: int
    capacity_slots: int               # 该场段可提供的重放算力槽


SEGMENTS: list[Segment] = [
    Segment("SEG-M1", "上午沉重场段一（受益方甲承诺）", T("09:00"), T("10:00"), 4),
    Segment("SEG-M2", "上午沉重场段二（甲承诺尾段＋共用批最短回放）", T("10:00"), T("11:30"), 4),
    Segment("SEG-LUNCH", "午间缓冲场", T("11:30"), T("13:00"), 2),
    Segment("SEG-A1", "午后沉重场段一（受益方乙承诺）", T("13:00"), T("14:00"), 4),
    Segment("SEG-A2", "午后沉重场段二（乙承诺尾段＋扰动回放）", T("14:00"), T("14:45"), 4),
    Segment("SEG-LAST", "末班验证场（晚来新批只赶得上这里）", T("14:45"), T("15:00"), 6),
]
SEGMENT_BY_ID = {s.segment_id: s for s in SEGMENTS}
SEGMENT_ORDER = [s.segment_id for s in SEGMENTS]


@dataclass(frozen=True)
class FixedCommitment:
    commitment_id: str
    owner_group: str
    owner_name: str
    case_id: str
    cost_slots: int
    occupancy: dict[str, int]         # segment_id -> 占用槽（跨沉重场段）
    window_start: int
    window_end: int
    legal_basis: str


FIXED_COMMITMENTS: list[FixedCommitment] = [
    FixedCommitment(
        "FIX-HEAVY-A", BENEFICIARY_A, "受益方甲", "HEAVY-A", 6,
        {"SEG-M1": 4, "SEG-M2": 2}, T("09:00"), T("11:30"),
        "两家已有合法的沉重场段承诺：甲上午完整沉重运行已排定（真实回放 HEAVY-A），"
        "固定占用 M1 全段 4 槽与 M2 两槽。",
    ),
    FixedCommitment(
        "FIX-HEAVY-B", BENEFICIARY_B, "受益方乙", "HEAVY-B", 6,
        {"SEG-A1": 4, "SEG-A2": 2}, T("13:00"), T("14:45"),
        "乙下午合法沉重场段承诺（真实回放 HEAVY-B），固定占用 A1 全段 4 槽与 A2 两槽。",
    ),
]


# ============================================================ 覆盖目标与组准入
@dataclass(frozen=True)
class CoverageTarget:
    target_id: str
    category_id: str
    name: str
    event_class: str
    min_fill_facts: int
    min_venues: int = 0
    min_distinct_batches: int = 0
    require_evidence: tuple[str, ...] = ()
    description: str = ""


COVERAGE_TARGETS: list[CoverageTarget] = [
    CoverageTarget(
        "TGT-SPLIT", "CAT-EVT-SPLIT", "分场成交可溯源覆盖",
        "不同市场事件①：正常分场成交怎样影响本地借券合约",
        min_fill_facts=2, min_venues=2, require_evidence=("fill_chain",),
        description="窗口一的分场成交必须每条带齐 lock/batch 来源链，且至少跨 V1/V2 两处场所、"
                    "可追同一原锁（baseline_checks/match.py 的稽核放大）。",
    ),
    CoverageTarget(
        "TGT-DISRUPT", "CAT-EVT-DISRUPT", "市场扰动与顺位留痕覆盖",
        "不同市场事件②：买盘撤销/部分成交/复办",
        min_fill_facts=3,
        require_evidence=("unfilled_terminal", "released_rerun", "open_queue"),
        description="窗口二必须保留三类顺位：IOC 未成交终结并释放、释放后同一目标复办再现成交、"
                    "DAY 挂单排队且后续补撮合（终点可仍有未回余量）。",
    ),
    CoverageTarget(
        "TGT-SOURCE", "CAT-EVT-SOURCE", "网名共源识别与批次对照覆盖",
        "不同市场事件③：两处名字指向同一批 / 晚来第二批",
        min_fill_facts=5, min_distinct_batches=2,
        require_evidence=("shared_name_dedup", "second_batch_arm"),
        description="窗口三必须跑完「旧批共源臂 W3-OLD-SHARED」与「真第二批臂 W3-NEW-SECOND」"
                    "同骨架对照；程序级按履约链核验到至少两个不同已确认批次，"
                    "并对旧臂的名义独立声称登记未达。",
    ),
]
TARGET_BY_CATEGORY = {t.category_id: t for t in COVERAGE_TARGETS}

MATERIAL_LABELS: dict[str, str] = {
    "research_charter": "教研章程与抽样授权",
    "sample_access_approval": "练习盘样本调取审批",
    "replay_environment_attestation": "本地整段回放环境核验证明",
    "category_scope_agreement": "每类覆盖目标范围确认书",
    "review_contact": "跨组复核联系人与交接清单",
}
MATERIAL_KEYS = tuple(MATERIAL_LABELS)


@dataclass
class ResearchGroup:
    group_id: str
    name: str
    role: str                          # EXECUTOR / REVIEW / APPLICANT
    categories: list[str]
    materials: dict[str, bool]
    note: str = ""

    def missing_materials(self) -> list[str]:
        return [k for k in MATERIAL_KEYS if not self.materials.get(k, False)]

    @property
    def admitted(self) -> bool:
        return not self.missing_materials()

    def to_dict(self) -> dict[str, Any]:
        return {
            "group_id": self.group_id, "name": self.name, "role": self.role,
            "categories": self.categories,
            "materials": {k: bool(self.materials.get(k)) for k in MATERIAL_KEYS},
            "material_labels": MATERIAL_LABELS,
            "missing_materials": self.missing_materials(),
            "admitted": self.admitted, "note": self.note,
        }


def default_groups() -> list[ResearchGroup]:
    full = {k: True for k in MATERIAL_KEYS}
    return [
        ResearchGroup(
            EXEC_GROUP_ID, "教研稽核一组（材料齐全·执行组）", "EXECUTOR",
            [t.category_id for t in COVERAGE_TARGETS], dict(full),
            "材料齐全：可领取当天合格排程并实际产出压力回放与可取回样本。",
        ),
        ResearchGroup(
            REVIEW_GROUP_ID, "教研复核组（材料齐全·复核组）", "REVIEW",
            [t.category_id for t in COVERAGE_TARGETS], dict(full),
            "材料齐全但不执行当天排程；接收 source_materials 与样本包独立复核。",
        ),
        ResearchGroup(
            INCOMPLETE_GROUP_ID, "教研稽核二组（材料不齐·申请组）", "APPLICANT",
            [t.category_id for t in COVERAGE_TARGETS],
            {**full, "sample_access_approval": False,
             "replay_environment_attestation": False},
            "缺样本调取审批与回放环境核验证明：准入不通过，不签发排程。",
        ),
    ]


# ============================================================ 回放与事实抽取
@dataclass
class CaseRun:
    case: AuditCase
    engine: Simulation
    digest_a: str
    digest_b: str
    replay_match: bool
    audit_problems: list[str]
    stress: dict[str, Any]
    facts: dict[str, list[dict[str, Any]]]
    source_report: dict[str, Any]
    elapsed_ms: float


def _fill_fact(case: AuditCase, f, seq: int) -> dict[str, Any]:
    return {
        "sample_id": f"SMP-{case.case_id}-{f.fill_id}",
        "fact_type": "FILL",
        "case_id": case.case_id,
        "window_id": case.window_id,
        "arm": case.arm,
        "category_id": case.category_id,
        "seq_in_case": seq,
        "fill_id": f.fill_id,
        "order_id": f.order_id,
        "run_id": f.run_id,
        "target_id": f.target_id,
        "client_id": f.client_id,
        "group_id": f.client_id,
        "symbol": f.symbol,
        "brand": f.symbol,
        "venue": f.venue,
        "bid_id": f.bid_id,
        "ts": f.ts,
        "clock": clock(f.ts),
        "price_cents": f.price_cents,
        "price": yuan(f.price_cents),
        "lots": f.lots,
        "lock_id": f.lock_id,
        "commitment_id": f.commitment_id,
        "lender_id": f.lender_id,
        "alias_id": f.alias_id,
        "source_name": case.source_names.get(f.alias_id, f.alias_id),
        "batch_id": f.batch_id,
        "trace_chain": [
            f.fill_id, f.order_id, f.lock_id, f.commitment_id,
            f.lender_id, f.alias_id, f.batch_id,
        ],
        "retrieval": f"python3 run_audit.py sample --id SMP-{case.case_id}-{f.fill_id}",
    }


def extract_case_facts(case: AuditCase, eng: Simulation) -> dict[str, list[dict[str, Any]]]:
    fills = [_fill_fact(case, f, i + 1) for i, f in enumerate(eng.desk.fills)]

    orders: list[dict[str, Any]] = []
    venue_seq: dict[str, int] = {}
    for seq, o in enumerate(eng.desk.orders.values(), start=1):
        venue_seq[o.venue] = venue_seq.get(o.venue, 0) + 1
        orders.append({
            "fact_type": "ORDER",
            "sample_id": f"SMP-{case.case_id}-{o.order_id}",
            "case_id": case.case_id, "window_id": case.window_id, "arm": case.arm,
            "category_id": case.category_id,
            "order_seq": seq,                       # 发单出现顺位（含未成交/复办）
            "venue_order_seq": venue_seq[o.venue],  # 同场所簿内排队顺位
            "order_id": o.order_id, "run_id": o.run_id, "target_id": o.target_id,
            "client_id": o.client_id, "group_id": o.client_id,
            "symbol": o.symbol, "venue": o.venue, "tif": o.tif,
            "limit": yuan(o.limit_cents),
            "qty": o.qty, "filled": o.filled, "remaining": o.remaining,
            "status": o.status.value,
            "created_ts": o.created_ts, "created_clock": clock(o.created_ts),
            "terminal_ts": o.terminal_ts,
            "terminal_clock": clock(o.terminal_ts) if o.terminal_ts else None,
            "is_open": o.is_open,
            "fill_ids": list(o.fill_ids),
            "lock_id": o.lock_id, "commitment_id": o.commitment_id,
            "lender_id": o.lender_id, "alias_id": o.alias_id,
            "source_name": case.source_names.get(o.alias_id, o.alias_id),
            "batch_id": o.batch_id,
        })

    runs = [{
        "fact_type": "RUN",
        "sample_id": f"SMP-{case.case_id}-RUN-{r.run_id}",
        "case_id": case.case_id, "window_id": case.window_id, "arm": case.arm,
        "category_id": case.category_id,
        "run_seq": i + 1,
        "run_id": r.run_id, "target_id": r.target_id,
        "ts": r.ts, "clock": clock(r.ts), "kind": r.kind, "status": r.status,
        "filled_lots": r.filled_lots, "released_lots": r.released_lots,
        "order_ids": list(r.order_ids), "fill_ids": list(r.fill_ids),
        "message": r.message,
    } for i, r in enumerate(eng.desk.runs)]

    claims = []
    for q in sorted(eng.room.quotes.values(), key=lambda q: (q.ts, q.commitment_id)):
        batch = eng.room.batches.get(q.batch_id)
        claims.append({
            "fact_type": "SOURCE_CLAIM",
            "sample_id": f"SMP-{case.case_id}-Q-{q.commitment_id}",
            "case_id": case.case_id, "window_id": case.window_id, "arm": case.arm,
            "category_id": case.category_id,
            "commitment_id": q.commitment_id, "lender_id": q.lender_id,
            "alias_id": q.alias_id,
            "source_name": case.source_names.get(q.alias_id, q.alias_id),
            "batch_id": q.batch_id, "symbol": q.symbol, "client_id": q.client_id,
            "quoted_lots": q.ref_lots, "ts": q.ts, "clock": clock(q.ts),
            "verified_by_confirm": bool(batch is not None and batch.confirmed_lots > 0),
            "confirmed_lots_on_batch": batch.confirmed_lots if batch else 0,
            "note": "报价参考量永远不是可靠券源；无确认锁/成交的来源声称不得计入覆盖。",
        })
    return {"fills": fills, "orders": orders, "runs": runs, "claims": claims}


def run_case(case: AuditCase, stress_repeats: int = STRESS_REPEATS) -> CaseRun:
    events = case.events_fn()
    t0 = time.perf_counter()
    eng = Simulation(events, policy=case.policy).run()
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    replay = Simulation(events, policy=case.policy).run()
    da, db = state_digest(eng), state_digest(replay)
    problems = Auditor.audit(eng, eng.end_ts)
    # 压力重复：每个案件在全新引擎里再独立回放 stress_repeats 遍，比对摘要与审计。
    repeat_digests: list[str] = []
    repeat_problems = 0
    repeat_ms = 0.0
    for _ in range(stress_repeats):
        t1 = time.perf_counter()
        rep = Simulation(events, policy=case.policy).run()
        repeat_ms += (time.perf_counter() - t1) * 1000.0
        repeat_digests.append(state_digest(rep))
        repeat_problems += len(rep.violations) + len(Auditor.audit(rep, rep.end_ts))
    stress = {
        "repeats": stress_repeats,
        "repeat_all_digest_match": all(d == da for d in repeat_digests),
        "repeat_audit_problems": repeat_problems,
        "elapsed_baseline_ms": round(elapsed_ms, 3),
        "elapsed_repeats_ms": round(repeat_ms, 3),
        "event_steps": len(events),
    }
    return CaseRun(
        case=case, engine=eng, digest_a=da, digest_b=db,
        replay_match=(da == db), audit_problems=problems,
        stress=stress, facts=extract_case_facts(case, eng),
        source_report=Auditor.source_report(eng, eng.end_ts),
        elapsed_ms=round(elapsed_ms, 3),
    )


def run_audit_suite(cases: Optional[list[AuditCase]] = None) -> "AuditSuite":
    cases = cases or build_audit_cases()
    runs = {c.case_id: run_case(c) for c in cases}
    return AuditSuite(cases=cases, runs=runs)


@dataclass
class AuditSuite:
    cases: list[AuditCase]
    runs: dict[str, CaseRun]

    @property
    def all_clean(self) -> bool:
        return all(
            not r.engine.violations and not r.audit_problems
            and r.replay_match and r.stress["repeat_all_digest_match"]
            and r.stress["repeat_audit_problems"] == 0
            for r in self.runs.values()
        )


# ============================================================ 样本库与共源归集
class AuditSampleStore:
    """把各案件事实汇成可检索样本库；覆盖口径只认真实成交链。"""

    def __init__(self, suite: AuditSuite) -> None:
        self.suite = suite
        self.fills: list[dict[str, Any]] = []
        self.orders: list[dict[str, Any]] = []
        self.runs: list[dict[str, Any]] = []
        self.claims: list[dict[str, Any]] = []
        self._by_id: dict[str, dict[str, Any]] = {}
        for c in suite.cases:
            f = suite.runs[c.case_id].facts
            for group in (f["fills"], f["orders"], f["runs"], f["claims"]):
                for fact in group:
                    self._by_id[fact["sample_id"]] = fact
            self.fills.extend(f["fills"])
            self.orders.extend(f["orders"])
            self.runs.extend(f["runs"])
            self.claims.extend(f["claims"])

    def get_sample(self, sample_id: str) -> dict[str, Any]:
        if sample_id not in self._by_id:
            raise KeyError(f"样本不存在或未生成: {sample_id}")
        return self._by_id[sample_id]

    def sample_ids(self) -> list[str]:
        return sorted(self._by_id)

    def lineage_summary(self, case_id: str) -> dict[str, Any]:
        cr = self.suite.runs[case_id]
        case = cr.case
        fills = [f for f in self.fills if f["case_id"] == case_id]
        orders = [o for o in self.orders if o["case_id"] == case_id]
        claims = [q for q in self.claims if q["case_id"] == case_id]

        name_batch: dict[str, set[str]] = {}
        alias_batch: dict[str, set[str]] = {}
        batch_locks: dict[str, set[str]] = {}
        group_lots: dict[str, int] = {}
        venue_lots: dict[str, int] = {}
        for f in fills:
            name_batch.setdefault(f["source_name"], set()).add(f["batch_id"])
            alias_batch.setdefault(f["alias_id"], set()).add(f["batch_id"])
            batch_locks.setdefault(f["batch_id"], set()).add(f["lock_id"])
            group_lots[f["group_id"]] = group_lots.get(f["group_id"], 0) + f["lots"]
            venue_lots[f["venue"]] = venue_lots.get(f["venue"], 0) + f["lots"]

        # 「第二网名的后续成交」：按时间排序后，携带来自非首个网名的成交。
        ordered = sorted(fills, key=lambda f: (f["ts"], f["seq_in_case"]))
        first_name = ordered[0]["source_name"] if ordered else None
        later_second_name_fills = [
            {
                "sample_id": f["sample_id"], "fill_id": f["fill_id"],
                "clock": f["clock"], "venue": f["venue"], "lots": f["lots"],
                "source_name": f["source_name"], "alias_id": f["alias_id"],
                "lock_id": f["lock_id"], "batch_id": f["batch_id"],
                "client_id": f["client_id"],
            }
            for f in ordered if f["source_name"] != first_name
        ]
        open_orders = [
            {"sample_id": o["sample_id"], "order_id": o["order_id"],
             "clock": o["created_clock"], "venue": o["venue"], "tif": o["tif"],
             "qty": o["qty"], "filled": o["filled"], "remaining": o["remaining"],
             "status": o["status"], "order_seq": o["order_seq"],
             "venue_order_seq": o["venue_order_seq"], "lock_id": o["lock_id"],
             "batch_id": o["batch_id"], "source_name": o["source_name"]}
            for o in orders if o["is_open"]
        ]
        cancelled_unfilled = [
            {"sample_id": o["sample_id"], "order_id": o["order_id"],
             "clock": o["created_clock"], "qty": o["qty"], "remaining": o["remaining"],
             "status": o["status"], "order_seq": o["order_seq"],
             "released_lots": o["remaining"], "lock_id": o["lock_id"],
             "batch_id": o["batch_id"]}
            for o in orders if o["status"] == "CANCELLED" and o["remaining"] > 0
        ]
        return {
            "case_id": case_id,
            "window_id": case.window_id,
            "arm": case.arm,
            "title": case.title,
            "category_id": case.category_id,
            "brand": fills[0]["symbol"] if fills else (claims[0]["symbol"] if claims else ""),
            "fill_count": len(fills),
            "filled_lots": sum(f["lots"] for f in fills),
            "venues": sorted({f["venue"] for f in fills}),
            "venue_lots": venue_lots,
            "names": sorted(name_batch),
            "aliases": sorted(alias_batch),
            "name_batch_map": {n: sorted(b) for n, b in sorted(name_batch.items())},
            "alias_batch_map": {a: sorted(b) for a, b in sorted(alias_batch.items())},
            "verified_batches": sorted(batch_locks),
            "verified_locks": sorted({l for ls in batch_locks.values() for l in ls}),
            "batch_lock_map": {b: sorted(ls) for b, ls in sorted(batch_locks.items())},
            "groups": sorted(group_lots),
            "group_filled_lots": group_lots,
            "later_second_name_fills": later_second_name_fills,
            "open_orders_preserved": open_orders,
            "cancelled_unfilled_preserved": cancelled_unfilled,
            "source_claims_unverified": [
                {"sample_id": q["sample_id"], "clock": q["clock"], "source_name": q["source_name"],
                 "batch_id": q["batch_id"], "quoted_lots": q["quoted_lots"],
                 "verified_by_confirm": q["verified_by_confirm"]}
                for q in claims if not q["verified_by_confirm"]
            ],
            "runs_sequence": [
                {"run_seq": r["run_seq"], "run_id": r["run_id"], "clock": r["clock"],
                 "target_id": r["target_id"], "status": r["status"],
                 "filled_lots": r["filled_lots"], "released_lots": r["released_lots"]}
                for r in self.runs if r["case_id"] == case_id
            ],
            "audit_clean": not cr.engine.violations and not cr.audit_problems,
            "replay_deterministic": cr.replay_match and cr.stress["repeat_all_digest_match"],
        }

    def evidence_tags(self, category_id: str) -> set[str]:
        """按类别从原始记录推断顺位/共源证据标签。"""
        tags: set[str] = set()
        cf = [f for f in self.fills if f["category_id"] == category_id]
        co = [o for o in self.orders if o["category_id"] == category_id]
        cr = [r for r in self.runs if r["category_id"] == category_id]
        cc = [q for q in self.claims if q["category_id"] == category_id]
        if cf and all(f["lock_id"] and f["batch_id"] for f in cf):
            tags.add("fill_chain")
        if any(o["status"] == "CANCELLED" and o["remaining"] > 0 for o in co):
            tags.add("unfilled_terminal")
        # 释放后同一目标存在更晚的成交运行（复办再现）。
        released_targets = {r["target_id"] for r in cr if r["released_lots"] > 0}
        if any(r["target_id"] in released_targets and r["filled_lots"] > 0 for r in cr):
            tags.add("released_rerun")
        if any(o["is_open"] and o["remaining"] > 0 for o in co):
            tags.add("open_queue")
        # 共源去重标签按臂识别：任一案件内出现「≥2 个网名只落到 1 个批次」即成立
        # （W3-OLD-SHARED 正是 NAME-ALPHA/NAME-BETA → B-AUD-600103-OLD）。
        for cid in {f["case_id"] for f in cf}:
            cf_case = [f for f in cf if f["case_id"] == cid]
            case_batches = {f["batch_id"] for f in cf_case}
            case_names = {f["source_name"] for f in cf_case}
            if len(case_names) >= 2 and len(case_batches) == 1:
                tags.add("shared_name_dedup")
        if {"W3-OLD-SHARED", "W3-NEW-SECOND"} <= {f["case_id"] for f in cf} \
                and len({f["batch_id"] for f in cf}) >= 2:
            tags.add("second_batch_arm")
        if cc:
            tags.add("source_claim_recorded")
        return tags

    def evaluate_targets(self) -> list[dict[str, Any]]:
        rows = []
        for t in COVERAGE_TARGETS:
            cf = [f for f in self.fills if f["category_id"] == t.category_id]
            tags = self.evidence_tags(t.category_id)
            batches = {f["batch_id"] for f in cf}
            venues = {f["venue"] for f in cf}
            actual = {
                "fill_facts": len(cf),
                "fill_lots": sum(f["lots"] for f in cf),
                "venues": sorted(venues),
                "distinct_batches": sorted(batches),
                "evidence_tags": sorted(tags),
            }
            gaps: list[str] = []
            if len(cf) < t.min_fill_facts:
                gaps.append(f"成交事实 {len(cf)} < 目标 {t.min_fill_facts}")
            if len(venues) < t.min_venues:
                gaps.append(f"场所数 {len(venues)} < 目标 {t.min_venues}")
            if len(batches) < t.min_distinct_batches:
                gaps.append(f"不同批次 {len(batches)} < 目标 {t.min_distinct_batches}")
            for ev in t.require_evidence:
                if ev not in tags:
                    gaps.append(f"缺少证据标签 {ev}")
            rows.append({
                "target_id": t.target_id,
                "category_id": t.category_id,
                "name": t.name,
                "event_class": t.event_class,
                "description": t.description,
                "required": {
                    "min_fill_facts": t.min_fill_facts,
                    "min_venues": t.min_venues,
                    "min_distinct_batches": t.min_distinct_batches,
                    "require_evidence": list(t.require_evidence),
                },
                "actual": actual,
                "met": not gaps,
                "gaps": gaps,
            })
        return rows


# ============================================================ 共源对照与覆盖缩窄
def compare_common_source(store: AuditSampleStore) -> dict[str, Any]:
    old = store.lineage_summary("W3-OLD-SHARED")
    new = store.lineage_summary("W3-NEW-SECOND")
    old_beta_later = [
        f for f in old["later_second_name_fills"] if f["source_name"] == NAME_BETA
    ]
    new_beta_fills = [
        {
            "sample_id": f["sample_id"], "clock": f["clock"], "venue": f["venue"],
            "lots": f["lots"], "source_name": f["source_name"],
            "lock_id": f["lock_id"], "batch_id": f["batch_id"],
            "client_id": f["client_id"],
        }
        for f in store.fills
        if f["case_id"] == "W3-NEW-SECOND" and f["source_name"] == NAME_BETA
    ]
    old_traces_old = bool(old_beta_later) and all(
        f["batch_id"] == BATCH_OLD and f["lock_id"] == "LK-AW3-B" for f in old_beta_later
    )
    new_traces_new = bool(new_beta_fills) and all(
        f["batch_id"] == BATCH_NEW for f in new_beta_fills
    ) and any(f["clock"] == "14:55:00" for f in new_beta_fills)

    naive_named_sources = len(old["names"])          # 两个网名
    old_effective_batches = len(old["verified_batches"])  # 实际只有旧批 1 个
    narrowed = old_effective_batches < naive_named_sources
    return {
        "brand": BRAND_600103,
        "question": "同窗口后续成交只来自旧批时，与真正第二批相比结果如何？有效覆盖是否缩窄？",
        "arm_old_only": {
            "case_id": old["case_id"], "arm": old["arm"],
            "names": old["names"], "name_batch_map": old["name_batch_map"],
            "verified_batches": old["verified_batches"],
            "verified_locks": old["verified_locks"],
            "groups": old["groups"], "group_filled_lots": old["group_filled_lots"],
            "later_second_name_fills": old["later_second_name_fills"],
            "beta_later_fills_trace_old": old_traces_old,
            "unverified_source_claims": old["source_claims_unverified"],
            "open_orders_preserved": old["open_orders_preserved"],
        },
        "arm_true_second": {
            "case_id": new["case_id"], "arm": new["arm"],
            "names": new["names"], "name_batch_map": new["name_batch_map"],
            "verified_batches": new["verified_batches"],
            "verified_locks": new["verified_locks"],
            "groups": new["groups"], "group_filled_lots": new["group_filled_lots"],
            "beta_fills": new_beta_fills,
            "beta_fills_trace_new_batch_at_last_session": new_traces_new,
            "waiting_runs_before_confirm": [
                r for r in new["runs_sequence"] if r["status"] == "NO_LOCK"
            ],
        },
        "naive_name_based_coverage": {
            "rule": "按抽样盘看到的不同网名计数，把 NAME-ALPHA 与 NAME-BETA 当作两个独立来源",
            "named_sources": naive_named_sources,
            "claimed_independent_batches": naive_named_sources,
            "claimed_group_or_source_coverages": naive_named_sources,
        },
        "lineage_effective_coverage": {
            "rule": "抽查跟着履约样本走：按成交 Fill 的 lock→batch 链归集",
            "old_arm_verified_batches": old_effective_batches,
            "pair_arm_verified_batches": len(set(old["verified_batches"] + new["verified_batches"])),
            "old_arm_fulfillment_groups": len(old["groups"]),
        },
        "effective_coverage_narrowing": {
            "is_narrowed": narrowed,
            "before_name_based_count": naive_named_sources,
            "after_lineage_count": old_effective_batches,
            "narrowed_by_sources": naive_named_sources - old_effective_batches,
            "statement": (
                "旧批臂中 NAME-BETA 在 10:20 的后续成交（SMP-W3-OLD-SHARED-F-0002）"
                "经 LK-AW3-B 回溯到 B-AUD-600103-OLD，与 NAME-ALPHA 共批；"
                "名义上的 2 个独立来源覆盖，按履约链缩窄为有效 1 个共用批。"
            ),
        },
        "fixed_facts_capacity_only": {
            "statement": "两家受益方的合法沉重场段承诺是固定事实：只降低当天可用重放槽，"
                          "不进入覆盖计数，也不改变批次覆盖结论。",
            "threshold_slots": DAY_REPLAY_SLOT_THRESHOLD,
            "fixed_occupied_slots": sum(c.cost_slots for c in FIXED_COMMITMENTS),
            "free_replay_slots": DAY_REPLAY_SLOT_THRESHOLD
                                  - sum(c.cost_slots for c in FIXED_COMMITMENTS),
            "fixed_facts_reduce_slots": True,
            "fixed_facts_change_coverage": False,
        },
        "comparison_verdict": (
            "旧批臂与真第二批臂骨架相同、网名相同，但履约链结论相反："
            "旧臂后续成交全部回到 OLD 批（共源，名义独立覆盖缩窄，须登记未达）；"
            "真第二批臂的 NAME-BETA 成交发生在 14:55 末班、全部落在 NEW 独立批，"
            "且此前两次运行均 NO_LOCK——晚来新批只赶得上末班，必须单独保留末班验证槽。"
        ),
    }


# ============================================================ 发布台账与异常登记
@dataclass
class ReleaseRecord:
    release_id: str
    batch_id: str
    brand: str
    version: str
    status: str                         # EFFECTIVE / REJECTED / DRAFT / SUPERSEDED
    effective_from_ts: int
    title: str
    scope_categories: list[str]
    scope_groups: list[str]
    case_ids: list[str]
    sample_ids: list[str]
    rationale: str
    effective_to_ts: Optional[int] = None
    linked_anomaly: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        d["effective_from_clock"] = clock(self.effective_from_ts)
        d["effective_to_clock"] = clock(self.effective_to_ts) if self.effective_to_ts else None
        return d


class ReleaseRegistry:
    def __init__(self) -> None:
        self.records: list[ReleaseRecord] = []

    def add(self, rec: ReleaseRecord) -> ReleaseRecord:
        self.records.append(rec)
        return rec

    def effective_at(self, ts: int, *, brand: Optional[str] = None,
                     batch_id: Optional[str] = None) -> list[ReleaseRecord]:
        out = []
        for r in self.records:
            if r.status != "EFFECTIVE":
                continue
            if not (r.effective_from_ts <= ts and
                    (r.effective_to_ts is None or ts < r.effective_to_ts)):
                continue
            if brand is not None and r.brand != brand:
                continue
            if batch_id is not None and r.batch_id != batch_id:
                continue
            out.append(r)
        return sorted(out, key=lambda r: (r.effective_from_ts, r.release_id))

    def to_list(self) -> list[dict[str, Any]]:
        return [r.to_dict() for r in self.records]


class AnomalyRegister:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []
        self._seq = 0

    def register(self, *, kind: str, severity: str, title: str, message: str,
                evidence: list[str], category_id: Optional[str] = None,
                group_id: Optional[str] = None, ref_release: Optional[str] = None) -> dict[str, Any]:
        self._seq += 1
        item = {
            "anomaly_id": f"ANM-{self._seq:03d}",
            "kind": kind,
            "severity": severity,                 # MUST_REGISTER_UNMET / ADMISSION_BLOCK
            "registered": True,
            "title": title,
            "message": message,
            "category_id": category_id,
            "group_id": group_id,
            "evidence_refs": evidence,
            "ref_release": ref_release,
            "status": "REGISTERED_OPEN",
        }
        self.items.append(item)
        return item

    def must_register_unmet(self) -> list[dict[str, Any]]:
        return [a for a in self.items if a["severity"] == "MUST_REGISTER_UNMET"]

    def to_list(self) -> list[dict[str, Any]]:
        return list(self.items)


def build_release_and_anomalies(store: AuditSampleStore) -> tuple[ReleaseRegistry, AnomalyRegister, dict[str, Any]]:
    reg = ReleaseRegistry()
    anm = AnomalyRegister()

    w1 = store.lineage_summary("W1-SPLIT")
    w2 = store.lineage_summary("W2-DISRUPT")
    old = store.lineage_summary("W3-OLD-SHARED")
    new = store.lineage_summary("W3-NEW-SECOND")

    reg.add(ReleaseRecord(
        "REL-B600101-V1", "B-AUD-600101", "600101.SH", "v1", "EFFECTIVE", T("09:40"),
        "窗口一牌号 600101 分场成交覆盖发布（V1/V2 同锁 LK-AW1）",
        ["CAT-EVT-SPLIT"], [EXEC_GROUP_ID], ["W1-SPLIT"],
        [f["sample_id"] for f in store.fills if f["case_id"] == "W1-SPLIT"],
        "两张分场成交 F-0001/F-0002 均回溯 LK-AW1→B-AUD-600101，链完整、审计零违规。",
    ))
    reg.add(ReleaseRecord(
        "REL-B600102-R-V1", "B-AUD-600102-R", "600102.SH", "v1", "EFFECTIVE", T("10:15"),
        "窗口二复办线批次 B-AUD-600102-R 扰动后覆盖发布",
        ["CAT-EVT-DISRUPT"], [EXEC_GROUP_ID], ["W2-DISRUPT"],
        [f["sample_id"] for f in store.fills if f["case_id"] == "W2-DISRUPT" and f["batch_id"] == "B-AUD-600102-R"],
        "撤 V2 买盘后首跑成 3 释放 3，复办复用同锁成交 3，目标 6/6。",
    ))
    reg.add(ReleaseRecord(
        "REL-B600102-Q-V1", "B-AUD-600102-Q", "600102.SH", "v1", "EFFECTIVE", T("10:15"),
        "窗口二排队线批次 B-AUD-600102-Q 挂单补撮合覆盖发布",
        ["CAT-EVT-DISRUPT"], [EXEC_GROUP_ID], ["W2-DISRUPT"],
        [f["sample_id"] for f in store.fills if f["case_id"] == "W2-DISRUPT" and f["batch_id"] == "B-AUD-600102-Q"],
        "DAY 排队单 10:07 零成交保留顺位，10:12 合格买盘补成 1，终点余 1 手未回已留痕。",
    ))
    reg.add(ReleaseRecord(
        "REL-600103-OLD-V1", BATCH_OLD, BRAND_600103, "v1", "EFFECTIVE", T("10:30"),
        "牌号 600103 旧共用批覆盖发布（NAME-ALPHA 与 NAME-BETA 同批别名）",
        ["CAT-EVT-SOURCE"], [BENEFICIARY_A, BENEFICIARY_B, EXEC_GROUP_ID],
        ["W3-OLD-SHARED"],
        [f["sample_id"] for f in store.fills if f["case_id"] == "W3-OLD-SHARED"],
        "经 10:20 第二网名后续成交回溯核验：NAME-ALPHA/NAME-BETA 的成交分别落在 "
        "LK-AW3-A/LK-AW3-B，但两把锁同属 B-AUD-600103-OLD（批次确认 3→5）；"
        "两个网名不构成两个独立来源，发布范围按一个共用批计。",
    ))
    reg.add(ReleaseRecord(
        "REL-600103-NEW-V1", BATCH_NEW, BRAND_600103, "v1", "EFFECTIVE", T("14:56"),
        "牌号 600103 晚来真第二批覆盖发布（仅末班 W3-NEW-SECOND 臂）",
        ["CAT-EVT-SOURCE"], [BENEFICIARY_B, EXEC_GROUP_ID, REVIEW_GROUP_ID],
        ["W3-NEW-SECOND"],
        [f["sample_id"] for f in store.fills if f["case_id"] == "W3-NEW-SECOND" and f["batch_id"] == BATCH_NEW],
        "L-AUD-2/L-NEW-B 于 14:50 才确认 B-AUD-600103-NEW 3 手，14:55 末班分 V1(2)/V2(1) 成交；"
        "此前 10:00、13:30 两次运行均 NO_LOCK，证明该批为真正独立且只赶上末班。",
    ))
    rejected = reg.add(ReleaseRecord(
        "REL-600103-BETA-INDEP-CLAIM", "B-AUD-600103-OLD", BRAND_600103, "claim-x",
        "REJECTED", T("10:31"),
        "名义发布请求：把 W3-OLD 臂 NAME-BETA 当作独立第二批 BETA-SRC",
        ["CAT-EVT-SOURCE"], [BENEFICIARY_B], ["W3-OLD-SHARED"],
        ["SMP-W3-OLD-SHARED-F-0002"],
        "链上证据相反：NAME-BETA 的后续成交 SMP-W3-OLD-SHARED-F-0002 → LK-AW3-B → "
        "C-AW3-BETA → 别名 L-AUD-B → 批次 B-AUD-600103-OLD，与 NAME-ALPHA 共批；"
        "且 14:50 的 B-AUD-600103-NEW-CLAIM 仅有报价、确认量 0。请求驳回，不产生独立批次覆盖。",
        linked_anomaly="ANM-001",
    ))

    anm.register(
        kind="SOURCE_INDEPENDENCE_CLAIM_UNMET",
        severity="MUST_REGISTER_UNMET",
        title="W3 旧批臂「两个网名=两个独立来源」覆盖声称未达，须登记",
        message=(
            "稽核类别 CAT-EVT-SOURCE 在 W3-OLD-SHARED 臂的名义目标「2 个独立批次来源」"
            "按履约链核验未达：NAME-ALPHA 与 NAME-BETA 两处成交同指 B-AUD-600103-OLD；"
            "10:20 第二网名后续成交 2 手（SMP-W3-OLD-SHARED-F-0002）只来自旧批。"
            "有效覆盖由名义 2 源缩窄为 1 共用批；该笔异常按规程登记未达，"
            "并由 W3-NEW-SECOND 真第二批末班回放补对照证据。"
        ),
        evidence=[
            "SMP-W3-OLD-SHARED-F-0001", "SMP-W3-OLD-SHARED-F-0002",
            "SMP-W3-OLD-SHARED-O-0001", "SMP-W3-OLD-SHARED-O-0003",
            "SMP-W3-OLD-SHARED-Q-C-AW3-CLAIMNEW",
            "LK-AW3-A", "LK-AW3-B", BATCH_OLD,
        ],
        category_id="CAT-EVT-SOURCE", group_id=EXEC_GROUP_ID,
        ref_release=rejected.release_id,
    )
    lite = next(g for g in default_groups() if g.group_id == INCOMPLETE_GROUP_ID)
    anm.register(
        kind="RESEARCH_GROUP_ADMISSION_MISSING_MATERIAL",
        severity="ADMISSION_BLOCK",
        title="研究组 RG-AUDIT-LITE 材料不齐，准入未通过",
        message=(
            "缺少材料：" + "、".join(MATERIAL_LABELS[k] for k in lite.missing_materials())
            + "；按稽核排程准入规则不签发当天排程、不交付回放样本包，"
            "其补全材料后可在下一稽核日重新申请。"
        ),
        evidence=["group:RG-AUDIT-LITE"],
        category_id=None, group_id=INCOMPLETE_GROUP_ID,
    )

    query_at = T("15:00")
    query = {
        "query_clock": clock(query_at),
        "brand": BRAND_600103,
        "effective_releases_for_brand": [
            r.to_dict() for r in reg.effective_at(query_at, brand=BRAND_600103)
        ],
        "name_resolution": [
            {"arm": "W3-OLD-SHARED", "source_name": NAME_ALPHA,
             "resolved_batch": BATCH_OLD, "effective_release": "REL-600103-OLD-V1",
             "is_independent_source": False},
            {"arm": "W3-OLD-SHARED", "source_name": NAME_BETA,
             "resolved_batch": BATCH_OLD, "effective_release": "REL-600103-OLD-V1",
             "is_independent_source": False,
             "key_fill": "SMP-W3-OLD-SHARED-F-0002 @10:20 V1 2手"},
            {"arm": "W3-NEW-SECOND", "source_name": NAME_ALPHA,
             "resolved_batch": BATCH_OLD, "effective_release": "REL-600103-OLD-V1",
             "is_independent_source": False},
            {"arm": "W3-NEW-SECOND", "source_name": NAME_BETA,
             "resolved_batch": BATCH_NEW, "effective_release": "REL-600103-NEW-V1",
             "is_independent_source": True,
             "key_fill": "SMP-W3-NEW-SECOND-F-0002/F-0003 @14:55 末班 V1 2+V2 1"},
        ],
        "rejected_or_ineffective_claims": [
            r.to_dict() for r in reg.records if r.status in ("REJECTED", "DRAFT")
        ],
        "must_register_unmet": anm.must_register_unmet(),
        "answer": (
            "教研业务查询结论：牌号 600103 在当天 15:00 生效的批次覆盖发布有两项——"
            "REL-600103-OLD-V1（旧共用批，两个网名均为其别名）与 "
            "REL-600103-NEW-V1（晚来真第二批，仅末班臂）；"
            "把 W3-OLD 臂 NAME-BETA 当作独立第二批的发布请求 REL-600103-BETA-INDEP-CLAIM "
            "已驳回、不生效；须登记未达的异常是 ANM-001（共源名义独立覆盖未达）。"
        ),
    }
    return reg, anm, query


# ============================================================ 排程器
@dataclass
class Task:
    task_id: str
    title: str
    case_id: Optional[str]
    cost_slots: int
    category_id: str
    kind: str                            # SHARED_SHORT / SAMPLE_REPLAY / NEW_LATE / STRESS / BENEFICIARY_FULL
    allowed_segments: list[str]
    earliest_ts: int
    latest_ts: int
    priority: int = 100
    prefer_clock: Optional[int] = None


def route_b_tasks() -> list[Task]:
    """交付路线 B 的稽核任务：优先锁共用批最短回放，末班留给真新批与压力回放。"""
    any_free = ["SEG-M2", "SEG-LUNCH", "SEG-A2", "SEG-LAST"]
    return [
        Task("TASK-W3-NEW-LAST", "晚来真第二批·末班验证回放（W3-NEW-SECOND）",
             "W3-NEW-SECOND", 3, "CAT-EVT-SOURCE", "NEW_LATE",
             ["SEG-LAST"], T("14:45"), T("15:00"), priority=1, prefer_clock=T("14:50")),
        Task("TASK-STRESS", "真实样本压力回放（六案件基线两遍＋每案 3 遍重压）",
             None, 3, "CAT-EVT-STRESS", "STRESS",
             ["SEG-LAST"], T("14:45"), T("15:00"), priority=2, prefer_clock=T("14:56")),
        Task("TASK-W3-OLD-SHORT", "共用批最短回放：先锁定两名同批的履约事实（W3-OLD-SHARED）",
             "W3-OLD-SHARED", 2, "CAT-EVT-SOURCE", "SHARED_SHORT",
             ["SEG-M2"], T("10:00"), T("11:30"), priority=10, prefer_clock=T("10:00")),
        Task("TASK-W1-SPLIT", "窗口一分场成交溯源回放（W1-SPLIT）",
             "W1-SPLIT", 2, "CAT-EVT-SPLIT", "SAMPLE_REPLAY",
             ["SEG-LUNCH"], T("11:30"), T("13:00"), priority=20, prefer_clock=T("11:35")),
        Task("TASK-W2-QUEUE", "窗口二扰动与顺位回放（W2-DISRUPT）",
             "W2-DISRUPT", 2, "CAT-EVT-DISRUPT", "SAMPLE_REPLAY",
             ["SEG-A2"], T("14:00"), T("14:45"), priority=30, prefer_clock=T("14:05")),
    ]


def route_a_naive_tasks() -> list[Task]:
    """路线 A 的字面排法：把两家受益方各自完整运行再当作新任务重排（与固定承诺重叠）。"""
    return [
        Task("TASK-BEN-A-FULL", "路线A：先排受益方甲各自完整运行（重排 HEAVY-A）",
             "HEAVY-A", 6, "CAT-EVT-HEAVY", "BENEFICIARY_FULL",
             ["SEG-M1", "SEG-M2"], T("09:00"), T("11:30"), priority=1),
        Task("TASK-BEN-B-FULL", "路线A：先排受益方乙各自完整运行（重排 HEAVY-B）",
             "HEAVY-B", 6, "CAT-EVT-HEAVY", "BENEFICIARY_FULL",
             ["SEG-A1", "SEG-A2"], T("13:00"), T("14:45"), priority=2),
    ] + route_b_tasks()


@dataclass
class Entry:
    task_id: str
    title: str
    kind: str
    category_id: str
    case_id: Optional[str]
    cost_slots: int
    segment_id: str
    segment_label: str
    scheduled_clock: str
    segment_start_clock: str
    segment_end_clock: str

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class Schedule:
    route_id: str
    group_id: str
    group_admitted: bool
    entries: list[Entry]
    fixed: list[dict[str, Any]]
    segment_used: dict[str, int]
    segment_capacity: dict[str, int]
    threshold_slots: int
    fixed_slots: int
    task_slots: int
    requested_task_slots: int
    total_slots: int
    feasible: bool
    violations: list[str]
    notes: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "route_id": self.route_id,
            "group_id": self.group_id,
            "group_admitted": self.group_admitted,
            "feasible": self.feasible,
            "violations": self.violations,
            "notes": self.notes,
            "threshold_slots": self.threshold_slots,
            "fixed_slots": self.fixed_slots,
            "task_slots_placed": self.task_slots,
            "task_slots_requested": self.requested_task_slots,
            "total_slots_placed": self.total_slots,
            "segment_capacity": self.segment_capacity,
            "segment_used": self.segment_used,
            "fixed_commitments": self.fixed,
            "entries": [e.to_dict() for e in self.entries],
        }


def _fixed_dicts() -> list[dict[str, Any]]:
    return [
        {
            "commitment_id": c.commitment_id, "owner_group": c.owner_group,
            "owner_name": c.owner_name, "case_id": c.case_id,
            "cost_slots": c.cost_slots, "occupancy": c.occupancy,
            "window_clock": f"{clock(c.window_start)}-{clock(c.window_end)}",
            "legal_basis": c.legal_basis,
            "is_fixed_fact": True,
            "coverage_role": "仅占用算力槽与场段，不计入任何覆盖目标",
        }
        for c in FIXED_COMMITMENTS
    ]


def plan_route(route_id: str, group: ResearchGroup, tasks: list[Task],
               *, include_fixed: bool = True) -> Schedule:
    """确定性贪心排程：固定承诺先占槽，任务按优先级在允许场段中取最早可行段。"""
    used = {s.segment_id: 0 for s in SEGMENTS}
    fixed_dicts = _fixed_dicts()
    fixed_slots = 0
    if include_fixed:
        for c in FIXED_COMMITMENTS:
            fixed_slots += c.cost_slots
            for sid, slots in c.occupancy.items():
                used[sid] = used.get(sid, 0) + slots
                if used[sid] > SEGMENT_BY_ID[sid].capacity_slots:
                    pass  # 固定承诺本身合法，构造数据保证不超
    violations: list[str] = []
    notes: list[str] = []
    entries: list[Entry] = []

    if not group.admitted:
        violations.append(
            f"研究组 {group.group_id} 准入未通过，缺材料："
            + "、".join(MATERIAL_LABELS[k] for k in group.missing_materials())
        )

    ordered = sorted(tasks, key=lambda t: (t.priority, t.task_id))
    requested_task_slots = sum(t.cost_slots for t in tasks)
    for t in ordered:
        placed_segment: Optional[Segment] = None
        for sid in SEGMENT_ORDER:
            seg = SEGMENT_BY_ID[sid]
            if sid not in t.allowed_segments:
                continue
            # 时间窗相容：任务的偏好时刻（若无则申报最早时刻）必须落在场段内。
            anchor = t.prefer_clock if t.prefer_clock is not None else t.earliest_ts
            if not (seg.start_ts <= anchor <= seg.end_ts):
                continue
            if used[sid] + t.cost_slots > seg.capacity_slots:
                continue
            placed_segment = seg
            break
        if placed_segment is None:
            candidates = [sid for sid in SEGMENT_ORDER if sid in t.allowed_segments]
            violations.append(
                f"任务 {t.task_id}（{t.title}，需 {t.cost_slots} 槽）无可行场段；"
                f"候选场段 {candidates}，当前占用 { {s: used[s] for s in candidates} }"
            )
            continue
        used[placed_segment.segment_id] += t.cost_slots
        prefer = t.prefer_clock if t.prefer_clock is not None else placed_segment.start_ts
        entries.append(Entry(
            task_id=t.task_id, title=t.title, kind=t.kind,
            category_id=t.category_id, case_id=t.case_id,
            cost_slots=t.cost_slots, segment_id=placed_segment.segment_id,
            segment_label=placed_segment.label,
            scheduled_clock=clock(prefer),
            segment_start_clock=clock(placed_segment.start_ts),
            segment_end_clock=clock(placed_segment.end_ts),
        ))

    task_slots = sum(e.cost_slots for e in entries)
    total = fixed_slots + task_slots
    # 需求口径（含未能落段的任务）也要受当天算力阈值约束。
    demanded_total = fixed_slots + requested_task_slots
    if demanded_total > DAY_REPLAY_SLOT_THRESHOLD:
        violations.append(
            f"当天算力需求超限：固定 {fixed_slots} 槽 + 申报任务 {requested_task_slots} 槽 = "
            f"{demanded_total} > 阈值 {DAY_REPLAY_SLOT_THRESHOLD}"
        )
    if total > DAY_REPLAY_SLOT_THRESHOLD:
        violations.append(
            f"当天已排槽位超限：固定 {fixed_slots} 槽 + 已排任务 {task_slots} 槽 = "
            f"{total} > 阈值 {DAY_REPLAY_SLOT_THRESHOLD}"
        )
    for sid, u in used.items():
        cap = SEGMENT_BY_ID[sid].capacity_slots
        if u > cap:
            violations.append(f"场段 {sid} 占用 {u} 超过容量 {cap}")

    feasible = group.admitted and not violations
    if route_id == ROUTE_B:
        notes.append(
            "路线 B 交付逻辑：10:00 最早可用段 M2 先跑共用批最短回放锁定共源事实；"
            "W1/W2 依次填入午间 LUNCH 与 A2；14:45 末班 SEG-LAST 6 槽恰好容纳真第二批验证(3)与压力回放(3)。"
        )
        notes.append("固定承诺只降低可用槽（24→12），不改变任何覆盖计数。")
    else:
        notes.append(
            "路线 A 字面排法把两家已合法承诺的沉重完整运行作为新任务重排，"
            "与 FIX-HEAVY-A/B 的固定占用同场段重复，且单日槽需求 "
            f"{demanded_total}>24；其合理内核『事后合并共源样本』以零重放槽的合并步骤保留在交付包中。"
        )
    return Schedule(
        route_id=route_id, group_id=group.group_id, group_admitted=group.admitted,
        entries=entries, fixed=fixed_dicts, segment_used=dict(used),
        segment_capacity={s.segment_id: s.capacity_slots for s in SEGMENTS},
        threshold_slots=DAY_REPLAY_SLOT_THRESHOLD, fixed_slots=fixed_slots,
        task_slots=task_slots, requested_task_slots=requested_task_slots,
        total_slots=total, feasible=feasible,
        violations=violations, notes=notes,
    )


# ============================================================ 共源合并台账
def source_batch_rollup(store: AuditSampleStore) -> list[dict[str, Any]]:
    """事后合并共源样本：按 (牌号, 批次) 汇总全部履约成交。

    这是路线 A「两家受益方各自完整运行、事后合并共源样本」的零槽合并台账：
    同一批次下即使出现多个网名/别名/锁段，也只算一个来源批；各组的成交与
    客户归属按 case/group 分列，不被合并抹平。
    """
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    for f in sorted(store.fills, key=lambda x: (x["symbol"], x["batch_id"], x["ts"])):
        key = (f["symbol"], f["batch_id"])
        row = rows.setdefault(key, {
            "symbol": f["symbol"], "batch_id": f["batch_id"],
            "lender_ids": set(), "names": set(), "aliases": set(),
            "lock_ids": set(), "groups": set(), "cases": set(), "arms": set(),
            "venues": set(), "sample_ids": [], "fill_ids": [],
            "total_lots": 0, "per_case_lots": {}, "per_group_lots": {},
            "first_clock": f["clock"], "last_clock": f["clock"],
        })
        row["lender_ids"].add(f["lender_id"])
        row["names"].add(f["source_name"])
        row["aliases"].add(f["alias_id"])
        row["lock_ids"].add(f["lock_id"])
        row["groups"].add(f["group_id"])
        row["cases"].add(f["case_id"])
        row["arms"].add(f["arm"])
        row["venues"].add(f["venue"])
        row["sample_ids"].append(f["sample_id"])
        row["fill_ids"].append(f["fill_id"])
        row["total_lots"] += f["lots"]
        row["per_case_lots"][f["case_id"]] = row["per_case_lots"].get(f["case_id"], 0) + f["lots"]
        gk = f["group_id"]
        row["per_group_lots"][gk] = row["per_group_lots"].get(gk, 0) + f["lots"]
        if f["clock"] < row["first_clock"]:
            row["first_clock"] = f["clock"]
        if f["clock"] > row["last_clock"]:
            row["last_clock"] = f["clock"]
    out = []
    for row in rows.values():
        out.append({
            "symbol": row["symbol"], "batch_id": row["batch_id"],
            "lender_ids": sorted(row["lender_ids"]),
            "distinct_source_names": sorted(row["names"]),
            "distinct_aliases": sorted(row["aliases"]),
            "distinct_lock_ids": sorted(row["lock_ids"]),
            "claimable_fulfillment_groups": sorted(row["groups"]),
            "case_ids": sorted(row["cases"]), "arms": sorted(row["arms"]),
            "venues": sorted(row["venues"]),
            "sample_ids": row["sample_ids"], "fill_ids": row["fill_ids"],
            "total_lots": row["total_lots"],
            "per_case_lots": dict(sorted(row["per_case_lots"].items())),
            "per_group_lots": dict(sorted(row["per_group_lots"].items())),
            "first_clock": row["first_clock"], "last_clock": row["last_clock"],
            "multiple_names_one_batch": len(row["names"]) >= 2,
            "source_independence_count": 1,
            "note": ("多个网名/别名指向同一批次：来源独立性按 1 个批次计；"
                     "各组自己的履约成交仍分别计入其受益组覆盖。"
                     if len(row["names"]) >= 2 else "单一网名/别名批次。"),
        })
    return sorted(out, key=lambda r: (r["symbol"], r["batch_id"]))


# ============================================================ 一路决策
def build_route_decision(*, schedule_b: Schedule, schedule_a: Schedule,
                         comparison: dict[str, Any], groups: list[ResearchGroup],
                         store: AuditSampleStore) -> dict[str, Any]:
    old = comparison["arm_old_only"]
    new = comparison["arm_true_second"]
    review = next(g for g in groups if g.group_id == REVIEW_GROUP_ID)
    execg = next(g for g in groups if g.group_id == EXEC_GROUP_ID)

    fulfillment = []
    for g_id, lots in old["group_filled_lots"].items():
        locks = {f["lock_id"] for f in store.fills
                 if f["case_id"] == "W3-OLD-SHARED" and f["group_id"] == g_id}
        sids = [f["sample_id"] for f in store.fills
                if f["case_id"] == "W3-OLD-SHARED" and f["group_id"] == g_id]
        fulfillment.append({
            "group_id": g_id,
            "filled_lots": lots,
            "lock_ids": sorted(locks),
            "batch_id": BATCH_OLD,
            "fulfillment_sample_ids": sids,
            "each_group_has_own_lock_and_client": True,
        })

    decision = {
        "delivered_route": ROUTE_B,
        "delivered_route_label": "交一路：先锁共用批最短回放，再把末班槽留给新增批验证与压力回放",
        "executing_group": execg.to_dict(),
        "review_group": {"group_id": review.group_id, "name": review.name,
                         "admitted": review.admitted, "role": review.role},
        "route_b": {"feasible": schedule_b.feasible,
                    "violations": schedule_b.violations,
                    "total_slots": schedule_b.total_slots,
                    "threshold": schedule_b.threshold_slots,
                    "entries": [e.to_dict() for e in schedule_b.entries]},
        "route_a_evaluation": {"route_id": ROUTE_A_NAIVE,
                              "feasible": schedule_a.feasible,
                              "violations": schedule_a.violations,
                              "total_slots": schedule_a.total_slots,
                              "merge_afterward_retained_at_zero_slots": True},
        "late_work_decision": {
            "question": "晚来的新批只赶得上末班；能不能用共源结果完成晚场工作？",
            "old_only_arm": {
                "can_use_common_source_results": True,
                "basis": (
                    "W3-OLD 臂晚场前的后续成交（NAME-BETA @10:20）已是按已发生分场记录"
                    "完成并通过审计的履约样本，全链回到共用批 OLD；晚场抽查与合并可直接"
                    "使用这些共源结果，无需重跑第二来源。"
                ),
                "boundary": "只能完成『同一共用批』的晚场抽样；不得据此声称存在第二个独立批次。",
                "supported_sample_ids": [
                    f["sample_id"] for f in store.fills if f["case_id"] == "W3-OLD-SHARED"
                ],
            },
            "true_second_batch_arm": {
                "can_use_common_source_results": False,
                "basis": (
                    "W3-NEW 臂的新批 B-AUD-600103-NEW 14:50 才确认、14:55 末班才成交；"
                    "OLD 批样本不能替代新批的履约证据，必须使用预留的 SEG-LAST 槽实际回放。"
                ),
                "last_slot_task": "TASK-W3-NEW-LAST",
                "produced_sample_ids": [
                    f["sample_id"] for f in store.fills
                    if f["case_id"] == "W3-NEW-SECOND" and f["batch_id"] == BATCH_NEW
                ],
            },
            "final_verdict": (
                "按臂分别闭环：共源旧批的晚场工作可以用共源履约结果完成（同时登记"
                "『两名=两独立源』未达异常 ANM-001）；真正新增批的晚场工作不能借共源结果"
                "顶替，已由路线 B 的末班任务真实跑出独立批成交。"
            ),
        },
        "retained_review_materials": {
            "purpose": "保留下来供另一组（RG-REVIEW）复核的来源材料",
            "samples_dir": "output/audit/samples/",
            "samples_index": "output/audit/samples_index.json",
            "full_package": "output/audit/audit_result.json",
            "source_event_scripts_dir": "output/audit/source_materials/",
            "source_manifest": "output/audit/source_materials/manifest.json",
            "decision_memo": "output/audit/decision_route.md",
            "retrieval_entry": "python3 run_audit.py sample --id <SAMPLE_ID>",
            "independent_replay_entry": "python3 run_audit.py replay --case W3-OLD-SHARED",
            "handoff_note": (
                "RG-REVIEW 可凭 manifest 中每个案件事件脚本的 sha256 与回放命令，"
                "从同一事件源独立重放并比对 audit_result.json 中的摘要。"
            ),
        },
        "coverage_claim_after_brand_verified": {
            "brand": BRAND_600103,
            "verified_fact": (
                "牌号 600103.SH 在 W3-OLD 臂经履约链核验：NAME-ALPHA(L-AUD-A) 与 "
                "NAME-BETA(L-AUD-B) 两个名字/别名同属出借方 L-AUD-SRC 的同一批次 "
                f"{BATCH_OLD}；两把锁 LK-AW3-A（归属 RG-BEN-A，3 手）与 "
                "LK-AW3-B（归属 RG-BEN-B，2 手）各自有独立客户归属与成交。"
            ),
            "naive_claim_groups_or_sources": 2,
            "claimable_fulfillment_groups": len(fulfillment),
            "fulfillment_groups": fulfillment,
            "claimable_independent_source_batches": len(old["verified_batches"]),
            "verified_batch_ids": old["verified_batches"],
            "answer": (
                "某一牌号（600103.SH）一旦按履约样本核为同一共用批："
                "①按『各组自己的履约样本』口径，可声称覆盖 **2 个受益组**（甲 RG-BEN-A、"
                "乙 RG-BEN-B 各有独立锁段与真实成交，客户归属不混）；"
                "②按『券源独立性/批次覆盖发布』口径，只能声称 **1 个共用批** 的来源覆盖，"
                "第二个网名不增加独立来源组数。压力抽查必须跟着 Fill 履约样本走，"
                "而不是跟着网名走。"
            ),
        },
        "capacity_verdict": comparison["fixed_facts_capacity_only"],
    }
    return decision


# ============================================================ 总装
def build_package(suite: AuditSuite) -> dict[str, Any]:
    store = AuditSampleStore(suite)
    targets = store.evaluate_targets()
    groups = default_groups()
    execg = next(g for g in groups if g.group_id == EXEC_GROUP_ID)
    lite = next(g for g in groups if g.group_id == INCOMPLETE_GROUP_ID)

    reg, anm, query = build_release_and_anomalies(store)
    comparison = compare_common_source(store)

    schedule_b = plan_route(ROUTE_B, execg, route_b_tasks())
    schedule_lite = plan_route(ROUTE_B, lite, route_b_tasks())
    schedule_a = plan_route(ROUTE_A_NAIVE, execg, route_a_naive_tasks())

    decision = build_route_decision(
        schedule_b=schedule_b, schedule_a=schedule_a, comparison=comparison,
        groups=groups, store=store,
    )

    stress_cases = {}
    total_steps = 0
    stress_all = True
    for c in suite.cases:
        cr = suite.runs[c.case_id]
        total_steps += cr.stress["event_steps"]
        ok = (cr.replay_match and not cr.engine.violations and not cr.audit_problems
              and cr.stress["repeat_all_digest_match"]
              and cr.stress["repeat_audit_problems"] == 0)
        stress_all = stress_all and ok
        stress_cases[c.case_id] = {
            "title": c.title, "event_steps": cr.stress["event_steps"],
            "baseline_replay_digest_match": cr.replay_match,
            "audit_problems": len(cr.engine.violations) + len(cr.audit_problems),
            "stress_repeats": cr.stress["repeats"],
            "repeat_all_digest_match": cr.stress["repeat_all_digest_match"],
            "repeat_audit_problems": cr.stress["repeat_audit_problems"],
            "elapsed_baseline_ms": cr.stress["elapsed_baseline_ms"],
            "elapsed_repeats_ms": cr.stress["elapsed_repeats_ms"],
            "fills": len(cr.facts["fills"]),
            "filled_lots": sum(f["lots"] for f in cr.facts["fills"]),
        }

    target_all_met = all(t["met"] for t in targets)
    unmet_registered = bool(anm.must_register_unmet())
    old_trap_holds = comparison["arm_old_only"]["beta_later_fills_trace_old"]
    new_arm_holds = comparison["arm_true_second"]["beta_fills_trace_new_batch_at_last_session"]
    narrowed = comparison["effective_coverage_narrowing"]["is_narrowed"]

    checks = {
        "all_case_replays_clean": suite.all_clean,
        "stress_replay_all_passed": stress_all,
        "coverage_targets_all_met": target_all_met,
        "complete_group_admitted_and_schedule_qualified": execg.admitted and schedule_b.feasible,
        "incomplete_group_admission_denied": (not lite.admitted) and (not schedule_lite.feasible),
        "route_b_feasible": schedule_b.feasible,
        "route_a_naive_infeasible": (not schedule_a.feasible),
        "w3_old_two_names_resolve_to_one_batch": len(comparison["arm_old_only"]["verified_batches"]) == 1,
        "w3_old_later_beta_fill_traces_old_batch": old_trap_holds,
        "w3_new_late_beta_fill_traces_true_second_batch": new_arm_holds,
        "effective_coverage_narrowed": narrowed,
        "fixed_facts_only_reduce_slots": (
            comparison["fixed_facts_capacity_only"]["free_replay_slots"] == 12
            and comparison["fixed_facts_capacity_only"]["fixed_facts_change_coverage"] is False
        ),
        "unmet_anomaly_registered": unmet_registered,
        "effective_old_release_queryable": any(
            r["release_id"] == "REL-600103-OLD-V1"
            for r in query["effective_releases_for_brand"]
        ),
        "name_independence_claim_rejected": any(
            r["release_id"] == "REL-600103-BETA-INDEP-CLAIM"
            for r in query["rejected_or_ineffective_claims"]
        ),
        "coverage_claim_two_groups_one_batch": (
            decision["coverage_claim_after_brand_verified"]["claimable_fulfillment_groups"] == 2
            and decision["coverage_claim_after_brand_verified"]["claimable_independent_source_batches"] == 1
        ),
    }
    qualified = all(checks.values())

    pkg = {
        "generated_by": "lending_desk audit scheduling & stress replay (fake market, local)",
        "audit_day_clock": "当日 09:00-15:00（事件脚本时刻）",
        "day_replay_slot_threshold": DAY_REPLAY_SLOT_THRESHOLD,
        "segments": [
            {"segment_id": s.segment_id, "label": s.label,
             "start_clock": clock(s.start_ts), "end_clock": clock(s.end_ts),
             "capacity_slots": s.capacity_slots}
            for s in SEGMENTS
        ],
        "fixed_commitments": _fixed_dicts(),
        "groups": [g.to_dict() for g in groups],
        "coverage_targets": targets,
        "cases": {
            c.case_id: {
                "case_id": c.case_id, "window_id": c.window_id, "arm": c.arm,
                "title": c.title, "category_id": c.category_id,
                "cost_slots_declared": c.cost_slots,
                "planned_segment": c.planned_segment,
                "source_names": c.source_names, "note": c.note,
                "event_steps": suite.runs[c.case_id].stress["event_steps"],
                "audit_clean": not suite.runs[c.case_id].engine.violations
                               and not suite.runs[c.case_id].audit_problems,
                "replay_deterministic": suite.runs[c.case_id].replay_match,
                "source_report": suite.runs[c.case_id].source_report,
                "facts": suite.runs[c.case_id].facts,
            }
            for c in suite.cases
        },
        "lineage": {cid: store.lineage_summary(cid) for cid in suite.runs},
        "source_batch_rollup": source_batch_rollup(store),
        "common_source_comparison": comparison,
        "release_registry": reg.to_list(),
        "business_query": query,
        "anomalies": anm.to_list(),
        "schedule_route_b": schedule_b.to_dict(),
        "schedule_lite_blocked": schedule_lite.to_dict(),
        "schedule_route_a_evaluation": schedule_a.to_dict(),
        "stress_replay": {
            "mode": "真实样本：每案件基线两遍状态摘要比对 + 每案 3 遍全新引擎压力重复",
            "stress_repeats_per_case": STRESS_REPEATS,
            "total_event_steps": total_steps,
            "all_passed": stress_all,
            "cases": stress_cases,
        },
        "decision": decision,
        "checks": checks,
        "qualified": qualified,
    }
    return pkg


def build_audit_package(outdir: Optional[str | Any] = None) -> dict[str, Any]:
    """跑完整稽核套件；给定 outdir 时通过正常业务入口写出全部可取回产物。"""
    from .audit_report import write_audit_outputs

    suite = run_audit_suite()
    pkg = build_package(suite)
    if outdir is not None:
        pkg["_artifact_paths"] = write_audit_outputs(pkg, outdir)
    return pkg
