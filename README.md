# 借券核定间 × 模拟卖单台（仅假行情 · 本地整段回放）

一个零第三方依赖的 Python 3.11 标准库工程，把题目中的两套柜台做成**事件脚本驱动、可整段本地回放、逐事件审计券源不变量**的模拟系统。所有行情、报价、锁券、撤单都是脚本事件，不接任何真实市场。

> 数量单位：**手**（整数，1 手 = 100 股）；价格内部用**分**整数（`1000 = 10.00 元/股`）；时间用当天秒数（`09:33:30`）。

## 一键运行

```bash
python3 run_demo.py                 # 跑全部 6 个剧情，打印中文摘要
                                    # 并写出 output/report.md 与 output/report.json
python3 run_demo.py --no-write      # 只打印不写文件
python3 run_audit.py                # 稽核排程层：6 个稽核案件真实回放 + 共源对照 +
                                    # 压力回放 + 合格排程，写出 output/audit/ 全套产物
python3 run_audit.py query          # 教研业务查询：哪项批次覆盖发布生效、哪笔异常须登记未达
python3 run_audit.py sample --id SMP-W3-OLD-SHARED-F-0002   # 按 id 取回单笔履约样本 JSON
python3 run_audit.py replay --case W3-NEW-SECOND            # 按案件独立重放
python3 -m unittest discover -s tests -v   # 41 个断言（21 剧情/不变量 + 20 稽核排程）
python3 -m compileall -q lending_desk run_demo.py run_audit.py tests baseline_checks
```

退出码非 0 当且仅当任一剧情出现审计违规、两遍回放不一致，或稽核总判定不合格。

三处「名字 vs 批次」短例可单独运行，先确认题面那层区别：

```bash
python3 baseline_checks/match.py              # V1/V2 两处成交追同一原锁 LK-S1
python3 baseline_checks/aliases.py            # L1-A/L1-B 两个网名共享批次 B-LED-600000
python3 baseline_checks/common_batch_audit.py # 稽核案件：两名同批、第二网名后续成交只回旧批；
                                              # 对照臂真第二批末班落独立批
```

## 模块地图

| 文件 | 职责 |
| --- | --- |
| `lending_desk/model.py` | 枚举与数据结构：`Event/Quote/Lock/Batch/Recall/Bid/SellOrder/Fill/Target/RunRecord`；单位与时间转换 |
| `lending_desk/ledger.py` | **借券核定间** `LendingRoom`：报价登记、正式锁券、共享批次数量更新、收回（带时刻与余量校验）、锁段覆盖台账（`filled/reserved`）、承诺覆盖查询 |
| `lending_desk/market.py` | **两处模拟买盘** `V1/V2`：买盘簿、限价合格深度、价格优先+时间优先撮合（成交价取买价）、买盘撤销 |
| `lending_desk/desk.py` | **模拟卖单台** `ExecutionDesk`：研究组合目标（目标敞口、允许卖空标记、冻结时刻、TIF、场所优先级）、整手限价发单、按场所深度路由拆单、IOC 未成交释放 / DAY 挂单等买盘、同一目标复办、`segmented` 与 `exclusive` 两种分配策略 |
| `lending_desk/engine.py` | 回放引擎 `Simulation`：事件排序应用、逐步审计 `Auditor`、从订单/成交原始记录独立重算券源覆盖、两遍状态摘要比对、`run_scenario` |
| `lending_desk/scenarios.py` | 6 个剧情的确定性事件脚本与核查视图（含参考量双花护栏、S5 备选独占策略对照回放） |
| `lending_desk/audit_scenarios.py` | **稽核排程专用 6 案件事件脚本**：W1 分场溯源、W2 扰动/顺位、W3 旧批共源臂与真第二批臂、HEAVY-A/B 两家沉重承诺 |
| `lending_desk/audit.py` | **稽核排程层**：成交事实抽取与全链样本库、网名共源归集与覆盖缩窄对照、每类覆盖目标、研究组材料准入、同日算力槽阈值与贪心排程、批次发布台账、异常登记、教研业务查询、一路决策总装 |
| `lending_desk/audit_report.py` | 稽核包落盘：`output/audit/` 下逐笔样本、索引、排程、压力回放、发布/异常、对照 JSON、`audit_report.md` 与 `decision_route.md`、来源材料 sha256 manifest |
| `run_audit.py` | 稽核业务入口（`run`/`query`/`sample`/`replay`/`list-cases`），退出码即稽核总判定 |
| `report.py` | 中文 Markdown 报告 + JSON 落盘 |
| `tests/test_lending_desk.py` | 21 个 unittest（剧情结果 + 不变量 + 护栏） |
| `tests/test_audit_schedule.py` | 20 个 unittest（稽核案件、共源对照、目标/准入/排程/台账/决策/产物 CLI） |
| `baseline_checks/{match,aliases,common_batch_audit}.py` | 三个可直接运行的短例：分场同锁、别名共批、稽核两名同批对照 |
| `output/report.md` / `report.json` | 最近一次基础剧情运行的完整报告 |
| `output/audit/` | 最近一次稽核运行的全套可取回产物（样本、排程、压力回放、发布/异常、决策备忘录、来源材料 manifest） |

## 数量状态机（核定间四态分明）

对每一段 `Lock`（一笔正式确认、归属明确的锁券）：

```
报价参考量 Quote.ref_lots        —— 仅报价，永远不进可分配池，不能当可靠券源
   └─ CONFIRM → Lock.lots（已正式锁券，Lock.client 写明“已经为谁锁”）
         ├─ reserve(发单占用)     → Lock.reserved（已发出未终结委托的未回手数）
         │     ├─ Fill 成交      → reserved -= f; Lock.filled += f（券源落地，覆盖具体成交）
         │     └─ 订单终结未成交  → release(remaining)（未用部分释放回可用池）
         └─ RECALL（带 ts）       → Lock.recalls，active = lots - 已生效收回
```

- **还没调用的可用量** `uncovered = active - filled - reserved`；
- 收回只允许作用于 `uncovered`（已成交的已交割、在途占用的须先释放），否则抛 `DeskError`；
- 同出借方两个接单别名（如 `L1-A`、`L1-B`）引用同一 `batch_id` 时，`Batch.confirmed_lots`
  随每份确认更新（S0：`0→3→6`；S3：`6→8`），但每把 Lock 保留各自的客户与来源别名/确认号。

**核心不变量（每个事件步 + 终点独立重算双重核验）**：

```
对每个锁段：Lock.filled（落地成交覆盖） + Σ 在途未回订单 remaining（发出未回委托）
          ≤ Lock.active_at(ts)（确认量 − 已生效收回）
```

并且台账计数必须与 `Fill` / `SellOrder` 原始记录重算结果逐段相等；两次独立回放的状态摘要必须完全一致。

## 剧情与答案（对应题面）

| 剧情 | 题面考点 | 实际回放结果 |
| --- | --- | --- |
| **S0 核定间机制** | 多出借方、有限期承诺、先参考后锁；两别名共享批次且确认间更新数量；保住客户与批次来源；区分报价/为谁锁/未调用/收回时刻；参考量不能给两客户当可靠券源 | 批次 `B-LED-600000` 两别名确认 `3+3=6`；`LK-LED-1` 09:40 收回 1、`LK-LED-2` 09:45 全额收回 3；护栏小账本证明确认前两客户可调用段均为 `[]`，超分与同段第二客户预留均被拦截 |
| **S1 普通成交** | 一笔锁券 + 足量市场相遇，确实卖出一笔；分场成交；委托人查承诺覆盖与余额 | `LK-S1` 4 手 → `T-S1` 一张策略运行拆成 V1/O-0001/F-0001 2 手、V2/O-0002/F-0002 2 手，均 @10.00；承诺 `C-S1` 覆盖两张成交共 4 手、余 0 |
| **S2 有额度无买家** | 仅有额度没有市场买家，不记实际卖出；未成交量后释放未用部分 | 锁 2 手，唯一买盘 19.90 < 限价 20.00；O-0001 发 2 手 0 成交、IOC 撤单并释放；`fills=[]`，锁可用恢复 2 |
| **S3 只撤部分锁券 + 复办** | 只撤部分锁券，对已有策略目标复办一次；共享批次更新 | 目标 6；09:59 撤回 `LK-S3` 2 手（时刻留痕）→ 10:01 首跑只按有效 4 手发单：V1 成 3 + V2 成 1；10:04 同出借方第二别名 `L1-B` 对同批次确认 +2（批次 6→8）；10:05 `S3-RERUN-1` 用 `LK-S3B` 在 V2 补齐 2；目标 6/6 |
| **S4 只拿掉场所买盘 + 复办** | 只拿掉一处场所买盘，复办同一目标；释放的券可再用且不双花 | V2 的 4 手买盘 10:00 被撤；10:01 首跑发 6（路由到 V1 的 2 手买盘）成 2，余 4 手 IOC 撤销并释放 `LK-S4` 预留；10:04 V1 新到 4 手买盘；10:05 复办同一目标，复用**已释放回池的同一锁段**成交 4；`LK-S4` 累计覆盖 6 = 确认 6，释放台账记 4 |
| **S5 时窗竞争（主剧情）** | 两组同价（≥10.00）各至少卖 1 手；仅 3 手可锁；易成交买盘先到快撤；第二家出借人最后才正式锁；二选一策略；留下真实成交/未成交短仓意向/松开借券的使用者；整段回放核券源不重复支撑成交与未回委托 | 选用**按每次已确认锁量分段发单**。时间线见下 |

### S5 时间线（`600010.SH`，限价 10.00）

| 时刻 | 事件 | 结果 |
| --- | --- | --- |
| 09:31 | V1 价优买盘 `10.05 × 3` 到达（容易成交） | 对手盘就位 |
| 09:32 | L1 经 `L1-A` 报参考承诺 `C-D1` 3 手 | 仅报价，不可用 |
| 09:32:30 | 早买盘 `B-EARLY` 撤销（先到却很快撤） | 卖单发出时已无该买盘 |
| 09:33 | L1 正式锁 `LK-D1` **1 手**（POOL 池，来源全链保留） | 全窗口锁券累计 1 |
| 09:33:30 | G1（`T-D1`，目标 1，IOC）分段发 O-0001 @V1 1 手 | 两场无合格买盘 → 0 成交撤单，**释放 LK-D1 1 手** |
| 09:40 | L2 经 `L2-B` 报参考 `C-D2` 2 手 | 第二家仍未正式锁 |
| 09:42 | V2 持久买盘 `B-V2` `10.00 × 2` 到达 | |
| 09:45 | `RUN_WAITING` 扫描：G1 复办，O-0002 路由 V2 | **F-0001 成交 1 手 @10.00，覆盖 LK-D1（松开的借券由 G1 重新拿到并落地）**；G2 无已核锁，`NO_LOCK` 不发单 |
| 10:05 | **L2 最后才转为正式锁券** `LK-D2` **2 手** | 全窗口正式可锁合计 **3 手** |
| 10:06 | G2（`T-D2`，目标 2，DAY）按 LK-D2 已确认量分段发 2：O-0003 路由 V2、O-0004 挂 V1 | O-0003 吃 V2 余 1 → **F-0002 成交 1 手 @10.00（G2 满足至少 1 手）**；O-0004 在 V1 无买盘，**1 手 NEW 未回**，持续预留 LK-D2 |
| 10:10 | 窗口结束快照 + 整段审计 | 见下 |

**S5 终点账（回放独立重算）**：

- 真实成交：**2 手**（G1 1、G2 1，两组都满足「同价以上至少一手」），共对应 `LK-D1` 1 + `LK-D2` 1；
- 此前尚未成交的短仓意向：**G2 还剩 1 手**（目标 2 − 成交 1）；
- 发出未回的委托：**O-0004（G2 / V1 / DAY / 余 1 手）**，占用 `LK-D2` 1；
- 松开的借券：`LK-D1` 的 1 手经「预留→IOC 零成交释放→09:45 再分配给 G1→F-0001 落地」闭环，
  两次义务时间不重叠，故同一段券源没有被重复支撑；
- 不变量：`LK-D1` 成交 1 + 在途 0 ≤ 有效 1（另有累计释放 1）；
  `LK-D2` 成交 1 + 在途 1 ≤ 有效 2；**3 手锁 = 2 落地 + 1 在途**，逐事件审计 0 违规，两遍回放摘要一致。

备选策略 `exclusive`（先独占足额锁券再接受卖出）也已在 `inspect_contention` 中独立回放并通过审计；其「不足额绝不发单」的闸门由 `test_exclusive_policy_waits_when_not_enough` 直接断言。

## 委托人查询

每次运行后，`output/report.md` 的「承诺覆盖查询」与 `output/report.json -> scenarios[*].inspect.coverage`
给出每笔承诺（`commitment_id`）的：报价量、锁券量、收回量与时刻、被哪些 `Fill` 覆盖（成交号/时刻/场所/价格/手数/订单/锁段）、
在途预留、还没调用的可用余量、链上全部委托状态。代码入口：

```python
from lending_desk.scenarios import build_results
for r in build_results():
    for c in r.inspect["coverage"]:
        print(c["commitment_id"], c["covered_fills"], c["available_lots"])
```

## 稽核排程层：两处名字指向同一批，压力抽查跟着哪份履约样本？

`run_audit.py` 在基础引擎之上叠加**稽核排程**业务层（`lending_desk/audit.py`、
`audit_scenarios.py`、`audit_report.py`）。核心口径只有一句：

> **抽样与覆盖归集跟着已发生的履约样本（`Fill → Lock → Commitment → Alias/网名 → Batch`
> 全链）走；两个不同网名即使在练习盘里是两个入口，只要成交链回到同一 `batch_id`，
> 就不得推定两个来源真正独立。**

教研机构向**三家仿真出借窗口**抽样，每个窗口对应一类市场事件覆盖目标；六个案件全部是
确定性事件脚本的真实整段回放（每案基线两遍摘要比对 + 每案 3 遍全新引擎压力重复，
41 个测试全绿，`run_audit.py` 退出码 0）。

| 案件 | 窗口/臂 | 市场事件考点 | 回放结果（真实） | 申报槽/计划场段 |
| --- | --- | --- | --- | --- |
| `W1-SPLIT` | W1 | 正常分场成交怎样影响本地合约 | `LK-AW1` 4 手 → V1 `F-0001` 2 + V2 `F-0002` 2，同批 `B-AUD-600101` | 2 / `SEG-LUNCH` |
| `W2-DISRUPT` | W2 | 撤买盘/部分成交/复办、顺位保留 | 首跑 V1 成 3、IOC 余 3 撤单释放；复办同锁再成 3（目标 6/6）；DAY 排队单 10:07 零成交挂单，10:12 补成 1、终点余 1 未回 | 2 / `SEG-A2` |
| `W3-OLD-SHARED` | W3·旧批共源臂 | **两名同批；同窗口后续成交只来自旧批** | `NAME-ALPHA`(L-AUD-A) 09:42 锁 `LK-AW3-A` 3；`NAME-BETA`(L-AUD-B) 09:48 锁 `LK-AW3-B` 2，两把锁同属 `B-AUD-600103-OLD`（批次 3→5）。甲 09:45 IOC 零成交释放、09:50 复用同锁 V2 成 3；乙 09:55 DAY 挂 V1，**10:20 后续成交 `SMP-W3-OLD-SHARED-F-0002` 2 手经 `LK-AW3-B` 仍回旧批**；14:50「新批 `B-AUD-600103-NEW-CLAIM`」仅报价、确认量 0 | 2 / `SEG-M2`（最早可用段，先锁共用批最短回放） |
| `W3-NEW-SECOND` | W3·真第二批臂 | 同骨架对照：晚来新批只赶得上末班 | 上午 `NAME-BETA` 只有报价，10:00、13:30 两次运行均 `NO_LOCK`；**14:50** L-AUD-2/L-NEW-B 才确认独立批 `B-AUD-600103-NEW` 3 手；**14:55 末班**分 V1 成 2（吃全天等待买盘）+ V2 成 1 | 3 / `SEG-LAST` |
| `HEAVY-A` | 固定事实 | 受益方甲合法沉重场段承诺 | 12 事件步、4 笔成交 8 手、审计干净 | 固定占 `SEG-M1` 4 + `SEG-M2` 2 = 6 槽 |
| `HEAVY-B` | 固定事实 | 受益方乙合法沉重场段承诺 | 12 事件步、2 笔成交 6 手、审计干净 | 固定占 `SEG-A1` 4 + `SEG-A2` 2 = 6 槽 |

### 共源对照与「有效覆盖是否缩窄」

`output/audit/common_source_comparison.json` 给出同骨架双臂的机器可读对照：

- **按网名名义计数**：`NAME-ALPHA` + `NAME-BETA` = 2 个独立来源声称；
- **按履约链有效归集（旧臂）**：只有 `B-AUD-600103-OLD` **1 个共用批**；
  第二网名 10:20 的后续成交是决定性证据（`SMP-W3-OLD-SHARED-F-0002 → LK-AW3-B → C-AW3-BETA → L-AUD-B → B-AUD-600103-OLD`）；
- 因此**当前发布的有效覆盖确实缩窄**：名义 2 源 → 有效 1 批（`effective_coverage_narrowing.is_narrowed=true`）；
- 真第二批臂证明对照不是「一律共源」：`NAME-BETA` 在 14:55 的两笔末班成交全部落在
  `B-AUD-600103-NEW`，且此前两次 `NO_LOCK` 等待顺位留痕——新批是真的，但只赶得上末班；
- **固定事实只降低可用重放槽**：同日算力阈值 24 槽，两家沉重承诺固定占用 12 槽，
  可用槽降为 12；固定承诺**不进入任何覆盖计数**，也不改变覆盖结论。

### 可抽核事实与「正常业务入口可取回的样本」

`AuditSampleStore` 从已完成记录抽取四类事实并保留顺位：

- `FILL`（16 笔）：每笔带完整来源链与 `sample_id`（如 `SMP-W3-OLD-SHARED-F-0002`），
  逐笔写成 `output/audit/samples/<sample_id>.json`，索引在 `samples_index.json`；
  取回入口 `python3 run_audit.py sample --id <sample_id>`；
- `ORDER`：发单出现顺位 `order_seq` 与同场所排队顺位 `venue_order_seq`，
  保留 `CANCELLED` 未成交终结（W2 O-0001 余 3 释放）与终点仍 `PARTIALLY_FILLED` 的排队单（W2 O-0003 余 1）；
- `RUN`：执行/复办/扫描的再次出现顺位（W2 `AW2-RUN1→AW2-RERUN-1`、W3-NEW 两次 `NO_LOCK` 等待、14:55 扫描 `TARGET_DONE`）；
- `SOURCE_CLAIM`：只有报价/声称、无确认锁的来源（W3-OLD 14:50 新批说法），`verified_by_confirm=false`，不得计入覆盖。

### 稽核排程：每类目标、组准入、算力阈值

- **每类覆盖目标**（`COVERAGE_TARGETS`，评估结果在 `audit_result.json -> coverage_targets`）：
  `CAT-EVT-SPLIT`（≥2 成交事实、跨 V1/V2、带 `fill_chain`）、
  `CAT-EVT-DISRUPT`（必须齐 `unfilled_terminal`/`released_rerun`/`open_queue` 三类证据）、
  `CAT-EVT-SOURCE`（≥5 成交、≥2 已核验批次、齐 `shared_name_dedup`+`second_batch_arm` 对照）。
  三个目标在真实样本上全部达成。
- **研究组准入**（材料清单 5 项：章程授权、样本审批、回放环境证明、范围确认、复核联系人）：
  `RG-AUDIT-OK`（执行组）与 `RG-REVIEW`（复核组）材料齐全准入；
  `RG-AUDIT-LITE` 缺 `sample_access_approval` 与 `replay_environment_attestation`，
  排程被准入拦截并登记 `ANM-002`。**材料齐全的一组实际产出了合格排程与压力回放输出。**
- **同一天可重放算力阈值**：`DAY_REPLAY_SLOT_THRESHOLD=24` 槽；六个场段容量
  M1=4/M2=4/LUNCH=2/A1=4/A2=4/LAST=6（合计 24）。排程器 `plan_route` 先放固定承诺，
  再按优先级把任务贪心落入最早可行场段，逐段与全天双校验。

**交付的一路 = 路线 B**（`ROUTE-B-SHARED-SHORT-FIRST-LAST-NEW`，`output/audit/audit_schedule.md`）：

| 时刻 | 场段 | 任务 | 槽 |
| --- | --- | --- | --- |
| 10:00 | `SEG-M2`（固定甲承诺占 2 后余 2） | `TASK-W3-OLD-SHORT` 共用批最短回放，先锁两名同批事实 | 2 |
| 11:35 | `SEG-LUNCH`（容量 2） | `TASK-W1-SPLIT` 分场溯源 | 2 |
| 14:05 | `SEG-A2`（固定乙承诺占 2 后余 2） | `TASK-W2-QUEUE` 扰动与顺位 | 2 |
| 14:50 | `SEG-LAST`（容量 6） | `TASK-W3-NEW-LAST` 真第二批末班验证 | 3 |
| 14:56 | `SEG-LAST` | `TASK-STRESS` 全案件压力回放 | 3 |

槽位账恰好 `24 = 固定 12 + 任务 12`，每个场段全部满容且不超。
路线 A 的字面排法（把两家受益方的完整沉重运行再当新任务重排）被评估为不可行：
6 槽的完整运行落不进容量 4 的单个沉重场段（与固定占用重复），且全天需求
`固定 12 + 申报任务 24 = 36 > 24`；其「事后合并共源样本」的合理内核以**零重放槽**的
合并步骤保留在交付包中（`decision.route_a_evaluation.merge_afterward_retained_at_zero_slots=true`）。

### 教研业务查询与异常登记

`python3 run_audit.py query`（或 `audit_result.json -> business_query`）回答：

- **哪项批次覆盖发布生效**（当日 15:00、牌号 `600103.SH`）：
  `REL-600103-OLD-V1`（旧共用批，10:30 起；`NAME-ALPHA`/`NAME-BETA` 都是其别名）与
  `REL-600103-NEW-V1`（晚来真第二批，14:56 起，仅末班臂）均 `EFFECTIVE`；
- **哪笔异常须登记未达**：`ANM-001 [MUST_REGISTER_UNMET]`——W3 旧臂「两个网名=两个
  独立批次来源」的名义覆盖声称按履约链未达（2 名 → 1 批，缩窄 1），发布请求
  `REL-600103-BETA-INDEP-CLAIM` 状态 `REJECTED` 并关联该异常；
  另有 `ANM-002` 登记材料不齐组准入被拒。

### 晚场决策与「某一牌号已核后能声称覆盖几组」

`output/audit/decision_route.md` 给出交一路的完整裁决：

1. **能不能用共源结果完成晚场工作——按臂分别闭环**：
   - 旧批共源臂：**能**。`NAME-BETA` 10:20 的后续成交本就是已完成、已审计的履约样本，
     晚场抽查/合并直接用共源结果；但边界是不得据此声称第二个独立批次，且 `ANM-001` 必须登记；
   - 真第二批臂：**不能用共源结果顶替**。新批 14:50 才确认、只赶末班，必须走路线 B
     预留的 `SEG-LAST` 槽实际回放（已跑出 `SMP-W3-NEW-SECOND-F-0002/F-0003`）。
2. **供另一组复核的来源材料**：`output/audit/samples/`（逐笔样本）、
   `samples_index.json`、`audit_result.json`、`source_materials/<案件>_events.json`
   与 `manifest.json`（每事件脚本 sha256 + 回放命令），复核组 `RG-REVIEW` 可凭
   `python3 run_audit.py replay --case <id>` 从同一事件源独立重放比对。
3. **牌号 `600103.SH` 已核后究竟能声称覆盖几组**：
   - 按**各组自己的履约样本**口径：可声称覆盖 **2 个受益组**——`RG-BEN-A`
     （`LK-AW3-A`，3 手）与 `RG-BEN-B`（`LK-AW3-B`，2 手）各有独立客户归属、
     独立锁段与真实成交，归属不混；
   - 按**券源独立性/批次覆盖发布**口径：只能声称 **1 个共用批**
     （`B-AUD-600103-OLD`）；第二个网名不增加独立来源组数。
   - 一句话：**压力抽查跟着履约样本走；一个已核牌号可以支撑两组的执行覆盖，
     但两处名字只算一个共用批的来源覆盖。**

稽核产物清单见 `output/audit/`：`audit_report.md`（汇总报告）、`decision_route.md`（决策备忘录）、
`audit_schedule.md/json`（合格排程）、`common_source_comparison.json`（双臂对照与缩窄）、
`batch_releases.json`（发布台账+业务查询）、`anomalies.json`（异常登记）、
`stress_replay.json`（压力回放）、`samples_index.json` + `samples/`（可取回样本）、
`source_materials/`（复核材料）。

## 设计上的关键取舍

1. **事件脚本即唯一事实源**：剧情只是有序 `Event` 列表；引擎每次从头回放，报告中的所有数字都由状态重算，
   并额外跑第二遍比对摘要，满足「用整段本地回放核」。
2. **订单与锁段一对一绑定**（跨场所拆单时子单共享同一 `lock_id`）：券源链可从任意成交/委托反向追到
   出借方→别名→批次→承诺→客户，也可正向查一笔承诺覆盖了哪些成交。
3. **参考量与锁券在类型层面分离**：分配器只认 `Lock`；任何对参考量的超用尝试在账本层抛错，而不是靠约定。
4. **不接外部行情/网络/依赖**：纯标准库，`python3` 即可复现；报告 JSON 可直接供下游校验。
5. **稽核覆盖以履约链为唯一归集口径**：`run_audit.py` 的样本库只从 `Fill/Order/Run` 原始记录抽取，
   网名/别名只是链上的展示字段；两名同批时按 `batch_id` 去重并把名义覆盖缩窄写成可核查结论，
   未达声称进异常台账而不是被报告抹平；排程的算力槽与场段是独立的容量账，固定承诺只占槽、不充当覆盖证据。
