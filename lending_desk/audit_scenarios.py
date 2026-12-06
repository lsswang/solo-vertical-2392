"""稽核排程专用事件脚本：教研机构向三家仿真出借窗口抽样的真实样本来源。

所有脚本仍是 ``Event`` 列表，由 :class:`lending_desk.engine.Simulation` 从头整段回放，
不接任何真实市场。六个案件构成稽核样本集：

- ``W1-SPLIT``        窗口一 / 正常分场成交事件：两处场所成交追同一原锁（短例放大版）；
- ``W2-DISRUPT``      窗口二 / 市场事件扰动：买盘撤销、IOC 未成交释放、复办再现、
                      DAY 挂单排队与后续补撮合（未成交与再次出现的顺位全部留痕）；
- ``W3-OLD-SHARED``   窗口三 / 共源网名对照·旧批臂：两个网名（NAME-ALPHA/NAME-BETA）
                      指向同一批 ``B-AUD-600103-OLD``，同窗口第二网名的后续成交
                      经锁段回溯只来自旧批；14:50 另有一个「新批」报价声称但无确认；
- ``W3-NEW-SECOND``   窗口三 / 共源网名对照·真第二批臂：同骨架，第二网名对应真正
                      独立批次 ``B-AUD-600103-NEW``，晚来的新批 14:50 才确认，只赶得上末班；
- ``HEAVY-A``/``HEAVY-B``  两家受益方已有合法沉重场段承诺的完整真实回放（固定事实）。

每个案件自带 ``source_names``：别名 -> 抽样盘上看到的「网名/来源名」。
稽核层只按成交记录里的 lock/batch 链认定来源，不按网名推定独立性。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .model import Event, EventType, P, T
from .scenarios import E


@dataclass(frozen=True)
class AuditCase:
    case_id: str
    window_id: str
    arm: str                 # main / old-only / true-second / heavy
    title: str
    category_id: str         # 对应的每类覆盖目标
    events_fn: Callable[[], list[Event]]
    cost_slots: int          # 该回放任务在当天算力阈值下申报的重放槽
    planned_segment: str     # 排程期望落入的场段
    policy: str = "segmented"
    source_names: dict[str, str] = field(default_factory=dict)
    note: str = ""


# ============================================================ W1 分场成交溯源
def w1_split_fill_events() -> list[Event]:
    return [
        E("09:15", EventType.REGISTER_TARGET, "AW1-T",
          target_id="T-AW1", client_id="RG-AUDIT-OK", symbol="600101.SH",
          desired_lots=4, limit_cents=P("10.00"), freeze_at=T("09:30"),
          tif="IOC", venues=["V1", "V2"], priority=1,
          name="稽核窗口一：600101 分场成交溯源目标 4 手"),
        E("09:16", EventType.QUOTE, "AW1-Q",
          commitment_id="C-AW1", lender_id="L-AW1", alias_id="L-AW1-A",
          batch_id="B-AUD-600101", symbol="600101.SH", client_id="RG-AUDIT-OK",
          ref_lots=4, valid_until=T("15:00"),
          note="窗口一唯一券源批（报价仅参考）"),
        E("09:20", EventType.CONFIRM, "AW1-C",
          lock_id="LK-AW1", commitment_id="C-AW1", confirm_id="CF-AW1",
          lender_id="L-AW1", alias_id="L-AW1-A", batch_id="B-AUD-600101",
          symbol="600101.SH", client_id="RG-AUDIT-OK", lots=4,
          valid_until=T("15:00"), dispatch=False),
        E("09:31", EventType.BID_ADD, "AW1-B1",
          bid_id="B-AW1-V1", venue="V1", symbol="600101.SH",
          price_cents=P("10.00"), lots=2),
        E("09:31", EventType.BID_ADD, "AW1-B2",
          bid_id="B-AW1-V2", venue="V2", symbol="600101.SH",
          price_cents=P("10.00"), lots=2),
        E("09:35", EventType.RUN_TARGET, "AW1-RUN",
          target_id="T-AW1", run_id="AW1-RUN1"),
        E("09:40", EventType.CLOSE, "AW1-END"),
    ]


# ============================================================ W2 扰动与顺位
def w2_disruption_queue_events() -> list[Event]:
    return [
        E("09:05", EventType.REGISTER_TARGET, "AW2-TR",
          target_id="T-AW2-RERUN", client_id="RG-AUDIT-OK", symbol="600102.SH",
          desired_lots=6, limit_cents=P("10.00"), freeze_at=T("09:30"),
          tif="IOC", venues=["V1", "V2"], priority=1,
          name="窗口二·复办线：撤场所买盘后释放并复用同一锁段"),
        E("09:06", EventType.REGISTER_TARGET, "AW2-TQ",
          target_id="T-AW2-QUEUE", client_id="RG-AUDIT-OK", symbol="600102.SH",
          desired_lots=2, limit_cents=P("10.00"), freeze_at=T("09:30"),
          tif="DAY", venues=["V2"], priority=2,
          name="窗口二·排队线：DAY 挂单先不成交、保留顺位，买盘到达后补撮合"),
        E("09:40", EventType.QUOTE, "AW2-QR",
          commitment_id="C-AW2-R", lender_id="L-AW2", alias_id="L-AW2-A",
          batch_id="B-AUD-600102-R", symbol="600102.SH", client_id="RG-AUDIT-OK",
          ref_lots=6, valid_until=T("15:00")),
        E("09:41", EventType.QUOTE, "AW2-QQ",
          commitment_id="C-AW2-Q", lender_id="L-AW2", alias_id="L-AW2-B",
          batch_id="B-AUD-600102-Q", symbol="600102.SH", client_id="RG-AUDIT-OK",
          ref_lots=2, valid_until=T("15:00")),
        E("09:50", EventType.CONFIRM, "AW2-CR",
          lock_id="LK-AW2-R", commitment_id="C-AW2-R", confirm_id="CF-AW2-R",
          lender_id="L-AW2", alias_id="L-AW2-A", batch_id="B-AUD-600102-R",
          symbol="600102.SH", client_id="RG-AUDIT-OK", lots=6,
          valid_until=T("15:00"), dispatch=False),
        E("09:51", EventType.CONFIRM, "AW2-CQ",
          lock_id="LK-AW2-Q", commitment_id="C-AW2-Q", confirm_id="CF-AW2-Q",
          lender_id="L-AW2", alias_id="L-AW2-B", batch_id="B-AUD-600102-Q",
          symbol="600102.SH", client_id="RG-AUDIT-OK", lots=2,
          valid_until=T("15:00"), dispatch=False),
        E("09:56", EventType.BID_ADD, "AW2-BRV1",
          bid_id="B-AW2-R-V1", venue="V1", symbol="600102.SH",
          price_cents=P("10.00"), lots=3),
        E("09:57", EventType.BID_ADD, "AW2-BRV2",
          bid_id="B-AW2-R-V2", venue="V2", symbol="600102.SH",
          price_cents=P("10.00"), lots=4),
        E("10:00", EventType.BID_CANCEL, "AW2-CANV2",
          bid_id="B-AW2-R-V2", note="扰动：只拿掉 V2 场所 4 手买盘"),
        E("10:01", EventType.RUN_TARGET, "AW2-RUN1",
          target_id="T-AW2-RERUN", run_id="AW2-RUN1",
          note="首跑：V1 深度 3 手先成 3，余 3 手 IOC 未成交撤单并释放 LK-AW2-R"),
        E("10:04", EventType.BID_ADD, "AW2-BRV1N",
          bid_id="B-AW2-R-V1-NEW", venue="V1", symbol="600102.SH",
          price_cents=P("10.00"), lots=4,
          note="市场在 V1 补来 4 手合格买盘（复办只需补 3）"),
        E("10:05", EventType.RUN_TARGET, "AW2-RERUN",
          target_id="T-AW2-RERUN", run_id="AW2-RERUN-1",
          note="对同一目标复办：复用释放回池的同一锁段成交 4"),
        E("10:06", EventType.BID_ADD, "AW2-BQLOW",
          bid_id="B-AW2-Q-LOW", venue="V2", symbol="600102.SH",
          price_cents=P("9.95"), lots=2,
          note="买价 9.95 < 限价 10.00，不满足撮合条件"),
        E("10:07", EventType.RUN_TARGET, "AW2-QRUN",
          target_id="T-AW2-QUEUE", run_id="AW2-Q-RUN1",
          note="DAY 单发出 2 手，簿上无合格买盘，0 成交挂单保留顺位"),
        E("10:12", EventType.BID_ADD, "AW2-BQOK",
          bid_id="B-AW2-Q-OK", venue="V2", symbol="600102.SH",
          price_cents=P("10.00"), lots=1,
          note="合格买盘到达，对排队中的 DAY 单补撮合 1 手，余 1 手仍未回"),
        E("10:15", EventType.CLOSE, "AW2-END"),
    ]


# ============================================================ W3 旧批共源臂
def w3_old_shared_name_events() -> list[Event]:
    """两个网名指向同一旧批；第二网名的后续成交只来自旧批。"""
    return [
        E("09:25", EventType.REGISTER_TARGET, "AW3-TA",
          target_id="T-AW3-A", client_id="RG-BEN-A", symbol="600103.SH",
          desired_lots=3, limit_cents=P("10.00"), freeze_at=T("09:30"),
          tif="IOC", venues=["V1", "V2"], priority=1,
          name="受益方甲：牌号 600103 目标 3 手（采样名 NAME-ALPHA）"),
        E("09:26", EventType.REGISTER_TARGET, "AW3-TB",
          target_id="T-AW3-B", client_id="RG-BEN-B", symbol="600103.SH",
          desired_lots=2, limit_cents=P("10.00"), freeze_at=T("09:30"),
          tif="DAY", venues=["V1", "V2"], priority=2,
          name="受益方乙：牌号 600103 目标 2 手（采样名 NAME-BETA）"),
        E("09:35", EventType.QUOTE, "AW3-QA",
          commitment_id="C-AW3-ALPHA", lender_id="L-AUD-SRC", alias_id="L-AUD-A",
          batch_id="B-AUD-600103-OLD", symbol="600103.SH", client_id="RG-BEN-A",
          ref_lots=3, valid_until=T("15:00"),
          note="网名 NAME-ALPHA（北岸仿真窗）报价，批次 OLD"),
        E("09:36", EventType.QUOTE, "AW3-QB",
          commitment_id="C-AW3-BETA", lender_id="L-AUD-SRC", alias_id="L-AUD-B",
          batch_id="B-AUD-600103-OLD", symbol="600103.SH", client_id="RG-BEN-B",
          ref_lots=2, valid_until=T("15:00"),
          note="网名 NAME-BETA（南岸仿真窗）报价——与 ALPHA 同一出借方同一旧批"),
        E("09:38", EventType.BID_ADD, "AW3-EARLY",
          bid_id="B-AW3-EARLY", venue="V1", symbol="600103.SH",
          price_cents=P("10.05"), lots=3, cancel_at=T("09:44"),
          note="价优易成交买盘先到却很快撤"),
        E("09:42", EventType.CONFIRM, "AW3-CA",
          lock_id="LK-AW3-A", commitment_id="C-AW3-ALPHA", confirm_id="CF-AW3-A",
          lender_id="L-AUD-SRC", alias_id="L-AUD-A", batch_id="B-AUD-600103-OLD",
          symbol="600103.SH", client_id="RG-BEN-A", lots=3,
          valid_until=T("15:00"), dispatch=False,
          note="ALPHA 名下正式锁 3 手（旧批第一批确认）"),
        E("09:44", EventType.BID_CANCEL, "AW3-CANEARLY",
          bid_id="B-AW3-EARLY", note="早买盘在首段发单前撤掉"),
        E("09:45", EventType.RUN_TARGET, "AW3-A-R1",
          target_id="T-AW3-A", run_id="AW3-A-R1",
          note="场1 首段：两场无合格买盘，IOC 3 手零成交撤单并释放 LK-AW3-A"),
        E("09:46", EventType.BID_ADD, "AW3-V2S1",
          bid_id="B-AW3-V2-S1", venue="V2", symbol="600103.SH",
          price_cents=P("10.00"), lots=3),
        E("09:48", EventType.CONFIRM, "AW3-CB",
          lock_id="LK-AW3-B", commitment_id="C-AW3-BETA", confirm_id="CF-AW3-B",
          lender_id="L-AUD-SRC", alias_id="L-AUD-B", batch_id="B-AUD-600103-OLD",
          symbol="600103.SH", client_id="RG-BEN-B", lots=2,
          valid_until=T("15:00"), dispatch=False,
          note="BETA 网名正式锁 2 手——确认仍写入同一旧批（批次 3→5），并非第二批"),
        E("09:50", EventType.RUN_TARGET, "AW3-A-R2",
          target_id="T-AW3-A", run_id="AW3-A-R2",
          note="场1 复办：复用 09:45 释放的 LK-AW3-A，V2 成交 3 手（ALPHA/旧批）"),
        E("09:55", EventType.RUN_TARGET, "AW3-B-R1",
          target_id="T-AW3-B", run_id="AW3-B-R1",
          note="场2：V2 买盘已被甲用尽，B 的 DAY 2 手路由 V1 无买盘，挂单保留顺位"),
        E("10:20", EventType.BID_ADD, "AW3-V1S2",
          bid_id="B-AW3-V1-S2", venue="V1", symbol="600103.SH",
          price_cents=P("10.00"), lots=2,
          note="V1 新到 2 手买盘，对 B 的排队 DAY 单补撮合"),
        E("14:50", EventType.QUOTE, "AW3-LATECLAIM",
          commitment_id="C-AW3-CLAIMNEW", lender_id="L-AUD-SRC", alias_id="L-AUD-B",
          batch_id="B-AUD-600103-NEW-CLAIM", symbol="600103.SH", client_id="RG-BEN-B",
          ref_lots=2, valid_until=T("15:00"),
          note="末班前后出现「新批」说法：仅报价、无确认锁、无成交，不能作为第二批证据"),
        E("14:55", EventType.RUN_WAITING, "AW3-LATESCAN",
          label="AW3-LATE-SCAN",
          note="末班扫描：两家目标均已达成，复办只产生 TARGET_DONE 顺位记录"),
        E("15:00", EventType.CLOSE, "AW3-END"),
    ]


# ============================================================ W3 真正第二批臂
def w3_true_second_batch_events() -> list[Event]:
    """同骨架：第二网名对应真正独立的新批，14:50 才确认，只赶得上末班。"""
    return [
        E("09:25", EventType.REGISTER_TARGET, "AW3N-TA",
          target_id="T-AW3N-A", client_id="RG-BEN-A", symbol="600103.SH",
          desired_lots=3, limit_cents=P("10.00"), freeze_at=T("09:30"),
          tif="IOC", venues=["V1", "V2"], priority=1,
          name="受益方甲：牌号 600103 目标 3 手（旧批 NAME-ALPHA）"),
        E("09:26", EventType.REGISTER_TARGET, "AW3N-TB",
          target_id="T-AW3N-B", client_id="RG-BEN-B", symbol="600103.SH",
          desired_lots=3, limit_cents=P("10.00"), freeze_at=T("09:30"),
          tif="IOC", venues=["V1", "V2"], priority=2,
          name="受益方乙：牌号 600103 目标 3 手（晚来真第二批 NAME-BETA）"),
        E("09:35", EventType.QUOTE, "AW3N-QA",
          commitment_id="C-AW3N-ALPHA", lender_id="L-AUD-SRC", alias_id="L-AUD-A",
          batch_id="B-AUD-600103-OLD", symbol="600103.SH", client_id="RG-BEN-A",
          ref_lots=3, valid_until=T("15:00")),
        E("09:40", EventType.QUOTE, "AW3N-QB",
          commitment_id="C-AW3N-BETA", lender_id="L-AUD-2", alias_id="L-NEW-B",
          batch_id="B-AUD-600103-NEW", symbol="600103.SH", client_id="RG-BEN-B",
          ref_lots=3, valid_until=T("15:00"),
          note="第二家出借人 L-AUD-2 经 NAME-BETA 报真正的新批（上午仅报价）"),
        E("09:38", EventType.BID_ADD, "AW3N-EARLY",
          bid_id="B-AW3N-EARLY", venue="V1", symbol="600103.SH",
          price_cents=P("10.05"), lots=3, cancel_at=T("09:44")),
        E("09:42", EventType.CONFIRM, "AW3N-CA",
          lock_id="LK-AW3N-A", commitment_id="C-AW3N-ALPHA", confirm_id="CF-AW3N-A",
          lender_id="L-AUD-SRC", alias_id="L-AUD-A", batch_id="B-AUD-600103-OLD",
          symbol="600103.SH", client_id="RG-BEN-A", lots=3,
          valid_until=T("15:00"), dispatch=False),
        E("09:44", EventType.BID_CANCEL, "AW3N-CANEARLY",
          bid_id="B-AW3N-EARLY"),
        E("09:45", EventType.RUN_TARGET, "AW3N-A-R1",
          target_id="T-AW3N-A", run_id="AW3N-A-R1",
          note="甲首段 IOC 无合格买盘零成交释放"),
        E("09:46", EventType.BID_ADD, "AW3N-V2S1",
          bid_id="B-AW3N-V2-S1", venue="V2", symbol="600103.SH",
          price_cents=P("10.00"), lots=3),
        E("09:50", EventType.RUN_TARGET, "AW3N-A-R2",
          target_id="T-AW3N-A", run_id="AW3N-A-R2",
          note="甲复办用旧批 LK-AW3N-A 在 V2 成交 3"),
        E("10:00", EventType.RUN_TARGET, "AW3N-B-W1",
          target_id="T-AW3N-B", run_id="AW3N-B-WAIT1",
          note="乙上午只有新批报价、无正式锁：NO_LOCK 不发单（等待顺位第 1 次）"),
        E("10:20", EventType.BID_ADD, "AW3N-V1S2",
          bid_id="B-AW3N-V1-S2", venue="V1", symbol="600103.SH",
          price_cents=P("10.00"), lots=2,
          note="V1 买盘 2 手全天有效，等待晚批"),
        E("13:30", EventType.RUN_TARGET, "AW3N-B-W2",
          target_id="T-AW3N-B", run_id="AW3N-B-WAIT2",
          note="午后仍无新批确认：NO_LOCK（等待顺位第 2 次，再次出现）"),
        E("14:50", EventType.CONFIRM, "AW3N-CB",
          lock_id="LK-AW3N-B", commitment_id="C-AW3N-BETA", confirm_id="CF-AW3N-B",
          lender_id="L-AUD-2", alias_id="L-NEW-B", batch_id="B-AUD-600103-NEW",
          symbol="600103.SH", client_id="RG-BEN-B", lots=3,
          valid_until=T("15:00"), dispatch=False,
          note="晚来的真正第二批 14:50 才正式锁 3 手——只赶得上末班场"),
        E("14:52", EventType.BID_ADD, "AW3N-V2LAST",
          bid_id="B-AW3N-V2-LAST", venue="V2", symbol="600103.SH",
          price_cents=P("10.00"), lots=2,
          note="末班 V2 买盘 2 手"),
        E("14:55", EventType.RUN_TARGET, "AW3N-B-R1",
          target_id="T-AW3N-B", run_id="AW3N-B-R1",
          note="末班按新批已确认 3 手分场发单：V1 吃全天等待买盘 2、V2 吃末班买盘 1"),
        E("15:00", EventType.CLOSE, "AW3N-END"),
    ]


# ============================================================ 两家受益方沉重场段承诺（固定事实）
def heavy_a_events() -> list[Event]:
    """受益方甲（RG-BEN-A）上午合法沉重场段的完整真实回放。"""
    return [
        E("09:00", EventType.REGISTER_TARGET, "HA-T1",
          target_id="T-HA1", client_id="RG-BEN-A", symbol="600201.SH",
          desired_lots=5, limit_cents=P("10.00"), freeze_at=T("09:05"),
          tif="IOC", venues=["V1", "V2"], priority=1,
          name="受益方甲沉重场段·目标一 5 手"),
        E("09:01", EventType.REGISTER_TARGET, "HA-T2",
          target_id="T-HA2", client_id="RG-BEN-A", symbol="600201.SH",
          desired_lots=3, limit_cents=P("10.00"), freeze_at=T("09:05"),
          tif="DAY", venues=["V1"], priority=2,
          name="受益方甲沉重场段·目标二 3 手（DAY 排队）"),
        E("09:05", EventType.QUOTE, "HA-Q",
          commitment_id="C-HA", lender_id="L-HEAVY-A", alias_id="L-HA-A",
          batch_id="B-HEAVY-A-600201", symbol="600201.SH", client_id="RG-BEN-A",
          ref_lots=8, valid_until=T("11:30")),
        E("09:10", EventType.CONFIRM, "HA-C1",
          lock_id="LK-HA1", commitment_id="C-HA", confirm_id="CF-HA1",
          lender_id="L-HEAVY-A", alias_id="L-HA-A", batch_id="B-HEAVY-A-600201",
          symbol="600201.SH", client_id="RG-BEN-A", lots=5,
          valid_until=T("11:30"), dispatch=False),
        E("09:12", EventType.CONFIRM, "HA-C2",
          lock_id="LK-HA2", commitment_id="C-HA", confirm_id="CF-HA2",
          lender_id="L-HEAVY-A", alias_id="L-HA-B", batch_id="B-HEAVY-A-600201",
          symbol="600201.SH", client_id="RG-BEN-A", lots=3,
          valid_until=T("11:30"), dispatch=False,
          note="同一沉重承诺经第二别名追加确认，批次 5→8"),
        E("09:20", EventType.BID_ADD, "HA-BV11",
          bid_id="B-HA-V1-1", venue="V1", symbol="600201.SH",
          price_cents=P("10.00"), lots=3),
        E("09:21", EventType.BID_ADD, "HA-BV21",
          bid_id="B-HA-V2-1", venue="V2", symbol="600201.SH",
          price_cents=P("10.00"), lots=5),
        E("09:30", EventType.RUN_TARGET, "HA-R1",
          target_id="T-HA1", run_id="HA-RUN1",
          note="目标一 5 手分 V1 成 3、V2 成 2"),
        E("09:40", EventType.BID_ADD, "HA-BV12",
          bid_id="B-HA-V1-2", venue="V1", symbol="600201.SH",
          price_cents=P("10.00"), lots=2),
        E("09:45", EventType.RUN_TARGET, "HA-R2",
          target_id="T-HA2", run_id="HA-RUN2",
          note="目标二 DAY 单 3 手先成 2、余 1 手排队"),
        E("10:30", EventType.BID_ADD, "HA-BV13",
          bid_id="B-HA-V1-3", venue="V1", symbol="600201.SH",
          price_cents=P("10.00"), lots=1,
          note="补来 1 手买盘，排队余单全部成交"),
        E("11:25", EventType.CLOSE, "HA-END"),
    ]


def heavy_b_events() -> list[Event]:
    """受益方乙（RG-BEN-B）下午合法沉重场段的完整真实回放。"""
    return [
        E("13:00", EventType.REGISTER_TARGET, "HB-T1",
          target_id="T-HB1", client_id="RG-BEN-B", symbol="600202.SH",
          desired_lots=4, limit_cents=P("10.00"), freeze_at=T("13:05"),
          tif="IOC", venues=["V1", "V2"], priority=1,
          name="受益方乙沉重场段·目标一 4 手"),
        E("13:01", EventType.REGISTER_TARGET, "HB-T2",
          target_id="T-HB2", client_id="RG-BEN-B", symbol="600202.SH",
          desired_lots=2, limit_cents=P("10.00"), freeze_at=T("13:05"),
          tif="DAY", venues=["V2"], priority=2,
          name="受益方乙沉重场段·目标二 2 手"),
        E("13:05", EventType.QUOTE, "HB-Q",
          commitment_id="C-HB", lender_id="L-HEAVY-B", alias_id="L-HB-A",
          batch_id="B-HEAVY-B-600202", symbol="600202.SH", client_id="RG-BEN-B",
          ref_lots=6, valid_until=T("14:45")),
        E("13:10", EventType.CONFIRM, "HB-C1",
          lock_id="LK-HB1", commitment_id="C-HB", confirm_id="CF-HB1",
          lender_id="L-HEAVY-B", alias_id="L-HB-A", batch_id="B-HEAVY-B-600202",
          symbol="600202.SH", client_id="RG-BEN-B", lots=4,
          valid_until=T("14:45"), dispatch=False),
        E("13:12", EventType.CONFIRM, "HB-C2",
          lock_id="LK-HB2", commitment_id="C-HB", confirm_id="CF-HB2",
          lender_id="L-HEAVY-B", alias_id="L-HB-B", batch_id="B-HEAVY-B-600202",
          symbol="600202.SH", client_id="RG-BEN-B", lots=2,
          valid_until=T("14:45"), dispatch=False),
        E("13:20", EventType.BID_ADD, "HB-BV21",
          bid_id="B-HB-V2-1", venue="V2", symbol="600202.SH",
          price_cents=P("10.00"), lots=4),
        E("13:25", EventType.RUN_TARGET, "HB-R1",
          target_id="T-HB1", run_id="HB-RUN1",
          note="目标一 4 手在 V2 全部成交"),
        E("13:30", EventType.BID_ADD, "HB-BV22",
          bid_id="B-HB-V2-2", venue="V2", symbol="600202.SH",
          price_cents=P("10.00"), lots=2),
        E("13:35", EventType.RUN_TARGET, "HB-R2",
          target_id="T-HB2", run_id="HB-RUN2",
          note="目标二 2 手在 V2 成交"),
        E("14:20", EventType.BID_ADD, "HB-BV1LOW",
          bid_id="B-HB-V1-LOW", venue="V1", symbol="600202.SH",
          price_cents=P("9.90"), lots=3,
          note="低于限价买盘，不影响已达成目标"),
        E("14:25", EventType.RUN_WAITING, "HB-SCAN",
          label="HB-LATE-SCAN",
          note="收尾扫描：目标均达成，留 TARGET_DONE 顺位"),
        E("14:45", EventType.CLOSE, "HB-END"),
    ]


def build_audit_cases() -> list[AuditCase]:
    return [
        AuditCase(
            case_id="W1-SPLIT", window_id="W1", arm="main",
            title="窗口一·正常分场成交（两处成交追同一原锁）",
            category_id="CAT-EVT-SPLIT", events_fn=w1_split_fill_events,
            cost_slots=2, planned_segment="SEG-LUNCH",
            source_names={"L-AW1-A": "NAME-W1-DESK"},
            note="baseline_checks/match.py 的稽核放大版：V1/V2 两张成交同锁同批。",
        ),
        AuditCase(
            case_id="W2-DISRUPT", window_id="W2", arm="main",
            title="窗口二·市场事件扰动（撤买盘/释放/复办/排队顺位）",
            category_id="CAT-EVT-DISRUPT", events_fn=w2_disruption_queue_events,
            cost_slots=2, planned_segment="SEG-A2",
            source_names={"L-AW2-A": "NAME-W2-A", "L-AW2-B": "NAME-W2-B"},
            note="未成交终结、释放后复办再现、DAY 排队补撮合三类顺位全部保留。",
        ),
        AuditCase(
            case_id="W3-OLD-SHARED", window_id="W3", arm="old-only",
            title="窗口三·共源网名旧批臂（两名同批，后续成交只来自旧批）",
            category_id="CAT-EVT-SOURCE", events_fn=w3_old_shared_name_events,
            cost_slots=2, planned_segment="SEG-M2",
            source_names={"L-AUD-A": "NAME-ALPHA", "L-AUD-B": "NAME-BETA"},
            note="稽核主对照 A：不能从两个网名推定两个独立来源。",
        ),
        AuditCase(
            case_id="W3-NEW-SECOND", window_id="W3", arm="true-second",
            title="窗口三·真第二批臂（晚来新批 14:50 确认，只赶末班）",
            category_id="CAT-EVT-SOURCE", events_fn=w3_true_second_batch_events,
            cost_slots=3, planned_segment="SEG-LAST",
            source_names={"L-AUD-A": "NAME-ALPHA", "L-NEW-B": "NAME-BETA"},
            note="稽核主对照 B：同牌号同网名骨架，第二批次确为独立新批。",
        ),
        AuditCase(
            case_id="HEAVY-A", window_id="HEAVY-A", arm="heavy",
            title="受益方甲·合法沉重场段承诺完整回放（固定事实）",
            category_id="CAT-EVT-HEAVY", events_fn=heavy_a_events,
            cost_slots=6, planned_segment="SEG-M1",
            source_names={"L-HA-A": "NAME-HA-A", "L-HA-B": "NAME-HA-B"},
            note="已合法排定的沉重场段，只占用算力槽与场段，不作为新增覆盖证据口径。",
        ),
        AuditCase(
            case_id="HEAVY-B", window_id="HEAVY-B", arm="heavy",
            title="受益方乙·合法沉重场段承诺完整回放（固定事实）",
            category_id="CAT-EVT-HEAVY", events_fn=heavy_b_events,
            cost_slots=6, planned_segment="SEG-A1",
            source_names={"L-HB-A": "NAME-HB-A", "L-HB-B": "NAME-HB-B"},
            note="已合法排定的沉重场段，只占用算力槽与场段，不作为新增覆盖证据口径。",
        ),
    ]
