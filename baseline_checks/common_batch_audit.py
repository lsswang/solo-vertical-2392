"""稽核短例：两处网名指向同一批时，压力抽查跟着履约样本走。

在稽核案件 W3-OLD-SHARED 上确认题面这层区别：
- 抽样盘上有两个不同网名 NAME-ALPHA / NAME-BETA（两个接单别名 L-AUD-A/L-AUD-B）；
- 但两处的真实成交经 Fill -> Lock -> Batch 回溯，只指向同一个旧批 B-AUD-600103-OLD；
- 尤其 10:20 挂在第二网名 NAME-BETA 名下的后续成交 F-0002，来源仍是旧批。

对照臂 W3-NEW-SECOND 证明：同骨架下若第二网名对应真正新批，14:55 末班成交会落到
独立批次 B-AUD-600103-NEW。网名本身不能推定来源独立。

运行：python3 baseline_checks/common_batch_audit.py
"""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lending_desk.engine import Simulation, Auditor  # noqa: E402
from lending_desk.audit_scenarios import (  # noqa: E402
    w3_old_shared_name_events, w3_true_second_batch_events,
)


def run(events):
    sim = Simulation(events).run()
    assert sim.violations == [] and Auditor.audit(sim, sim.end_ts) == []
    return sim


old = run(w3_old_shared_name_events())
new = run(w3_true_second_batch_events())

# --- 旧批共源臂：两个网名、两把锁、一个共用批 -----------------------------
old_fills = old.desk.fills
old_batches = {f.batch_id for f in old_fills}
old_names = {f.alias_id for f in old_fills}
assert old_batches == {"B-AUD-600103-OLD"}, old_batches
assert old_names == {"L-AUD-A", "L-AUD-B"}, old_names
assert old.room.batches["B-AUD-600103-OLD"].aliases == {"L-AUD-A", "L-AUD-B"}
assert old.room.batches["B-AUD-600103-OLD"].confirmed_lots == 5

# 第二网名（L-AUD-B / NAME-BETA）的后续成交：10:20 V1 2 手，回溯 LK-AW3-B -> 旧批。
beta_later = next(f for f in old_fills if f.alias_id == "L-AUD-B")
assert (beta_later.fill_id, beta_later.ts, beta_later.venue, beta_later.lots) == (
    "F-0002", 10 * 3600 + 20 * 60, "V1", 2,
)
assert beta_later.lock_id == "LK-AW3-B"
assert beta_later.batch_id == "B-AUD-600103-OLD"

# 14:50 的「新批」说法只有报价、确认量为 0，不能当第二批证据。
claim = old.room.batches["B-AUD-600103-NEW-CLAIM"]
assert claim.confirmed_lots == 0 and claim.confirm_ids == []

# --- 真第二批对照臂：第二网名的末班成交落到独立新批 -----------------------
new_beta = [f for f in new.desk.fills if f.alias_id == "L-NEW-B"]
assert len(new_beta) == 2 and sum(f.lots for f in new_beta) == 3
assert {f.batch_id for f in new_beta} == {"B-AUD-600103-NEW"}
assert all(f.ts == 14 * 3600 + 55 * 60 for f in new_beta)
assert {f.venue for f in new_beta} == {"V1", "V2"}
# 新批 14:50 才确认；此前乙目标两次运行均 NO_LOCK。
assert [r.status for r in new.desk.runs if r.target_id == "T-AW3N-B"] == [
    "NO_LOCK", "NO_LOCK", "FILLED",
]

print("Two network names share one old batch; the later NAME-BETA fill traces to it.")
print("The control arm with a true second batch lands its last-session fills on B-AUD-600103-NEW.")
print("Stress sampling follows the fulfillment fill chain, not the display names.")
