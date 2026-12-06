# 稽核排程 × 共源券源压力回放报告（仅假行情 · 本地整段回放）

> 教研机构向三家仿真出借窗口抽样，检查不同市场事件怎样影响本地借券合约。全部事实来自 `lending_desk` 事件脚本的真实整段回放；数量单位「手」，价格内部为分。

**稽核总判定：合格 ✅（材料齐全组已给出合格排程与压力回放，全部核查通过）**

| 核查项 | 结果 |
| --- | --- |
| 六个案件回放零审计违规 | ✅ |
| 压力回放（多遍独立重放）摘要全一致 | ✅ |
| 每类覆盖目标全部达成 | ✅ |
| 材料齐全组准入且路线 B 排程合格 | ✅ |
| 材料不齐组准入被拒 | ✅ |
| 交付路线 B 在阈值/场段内可行 | ✅ |
| 路线 A 字面重排方案不可行（重复占用/超阈值） | ✅ |
| W3 旧臂两名解析为同一批 | ✅ |
| 旧臂第二网名后续成交只回溯旧批 | ✅ |
| 真第二批臂末班成交回溯独立新批 | ✅ |
| 名义覆盖→有效覆盖缩窄已验证 | ✅ |
| 固定事实只降可用槽（24→12） | ✅ |
| 未达异常已登记 | ✅ |
| 教研业务可查生效的旧批覆盖发布 | ✅ |
| 网名独立批次发布请求已驳回 | ✅ |
| 牌号已核后：覆盖 2 组履约 / 1 个共用批 | ✅ |

## 一、三家窗口与六个真实回放案件

| 案件 | 窗口 | 臂 | 覆盖类别 | 事件步 | 成交手数 | 成交笔数 | 审计/确定性 | 申报槽 | 计划场段 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| W1-SPLIT | W1 | main | CAT-EVT-SPLIT | 7 | 4 | 2 | ✅ | 2 | SEG-LUNCH |
| W2-DISRUPT | W2 | main | CAT-EVT-DISRUPT | 16 | 7 | 3 | ✅ | 2 | SEG-A2 |
| W3-OLD-SHARED | W3 | old-only | CAT-EVT-SOURCE | 16 | 5 | 2 | ✅ | 2 | SEG-M2 |
| W3-NEW-SECOND | W3 | true-second | CAT-EVT-SOURCE | 17 | 6 | 3 | ✅ | 3 | SEG-LAST |
| HEAVY-A | HEAVY-A | heavy | CAT-EVT-HEAVY | 12 | 8 | 4 | ✅ | 6 | SEG-M1 |
| HEAVY-B | HEAVY-B | heavy | CAT-EVT-HEAVY | 12 | 6 | 2 | ✅ | 6 | SEG-A1 |


短例确认：`python3 baseline_checks/match.py`（V1/V2 两成交同追 LK-S1）与 `python3 baseline_checks/aliases.py`（L1-A/L1-B 两别名共享 B-LED-600000）均通过；新增 `baseline_checks/common_batch_audit.py` 在稽核案件上复核同一层区别。

## 二、两处名字指向同一批：旧批臂 vs 真正第二批

| 对照维度 | W3-OLD-SHARED（旧批共源臂） | W3-NEW-SECOND（真第二批臂） |
| --- | --- | --- |
| 抽样网名 | NAME-ALPHA, NAME-BETA | NAME-ALPHA, NAME-BETA |
| 网名→批次链 | {"NAME-ALPHA": ["B-AUD-600103-OLD"], "NAME-BETA": ["B-AUD-600103-OLD"]} | {"NAME-ALPHA": ["B-AUD-600103-OLD"], "NAME-BETA": ["B-AUD-600103-NEW"]} |
| 履约核验批次 | B-AUD-600103-OLD | B-AUD-600103-NEW, B-AUD-600103-OLD |
| 核验锁段 | LK-AW3-A, LK-AW3-B | LK-AW3N-A, LK-AW3N-B |
| 受益组成交手数 | {"RG-BEN-A": 3, "RG-BEN-B": 2} | {"RG-BEN-A": 3, "RG-BEN-B": 3} |
| 第二网名关键后续成交 | 10:20:00 V1 2手 SMP-W3-OLD-SHARED-F-0002→B-AUD-600103-OLD | 14:55:00 V1 2手 SMP-W3-NEW-SECOND-F-0002→B-AUD-600103-NEW; 14:55:00 V2 1手 SMP-W3-NEW-SECOND-F-0003→B-AUD-600103-NEW |
| 是否只来自所述批 | 旧批成立=是 ✅ | 真新批末班成立=是 ✅ |
| 等待顺位 | — | 10:00:00 AW3N-B-WAIT1 NO_LOCK; 13:30:00 AW3N-B-WAIT2 NO_LOCK |
| 未证实来源声称 | 14:50:00 NAME-BETA→B-AUD-600103-NEW-CLAIM 报价2手(确认量0) | 无 |

**有效覆盖缩窄核验：是 ✅**——名义网名计数 2 个独立来源，按履约链有效归集为 1 个共用批（缩窄 1）。旧批臂中 NAME-BETA 在 10:20 的后续成交（SMP-W3-OLD-SHARED-F-0002）经 LK-AW3-B 回溯到 B-AUD-600103-OLD，与 NAME-ALPHA 共批；名义上的 2 个独立来源覆盖，按履约链缩窄为有效 1 个共用批。
固定事实边界：阈值 24 槽 − 固定承诺 12 槽 = 可用 12 槽；固定事实**只降低可用重放槽**，改变覆盖计数 = 否 ❌。

**事后合并共源样本台账**（按牌号+批次合并全部履约成交，明细见 `source_batch_rollup.json`）：
| 牌号 | 批次 | 网名集合 | 可声称履约组 | 合计手 | 分案件手数 | 多名同批 |
| --- | --- | --- | --- | --- | --- | --- |
| 600101.SH | B-AUD-600101 | NAME-W1-DESK | RG-AUDIT-OK | 4 | {"W1-SPLIT": 4} | 否 |
| 600102.SH | B-AUD-600102-Q | NAME-W2-B | RG-AUDIT-OK | 1 | {"W2-DISRUPT": 1} | 否 |
| 600102.SH | B-AUD-600102-R | NAME-W2-A | RG-AUDIT-OK | 6 | {"W2-DISRUPT": 6} | 否 |
| 600103.SH | B-AUD-600103-NEW | NAME-BETA | RG-BEN-B | 3 | {"W3-NEW-SECOND": 3} | 否 |
| 600103.SH | B-AUD-600103-OLD | NAME-ALPHA, NAME-BETA | RG-BEN-A, RG-BEN-B | 8 | {"W3-NEW-SECOND": 3, "W3-OLD-SHARED": 5} | 是（按 1 批计源） |
| 600201.SH | B-HEAVY-A-600201 | NAME-HA-A, NAME-HA-B | RG-BEN-A | 8 | {"HEAVY-A": 8} | 是（按 1 批计源） |
| 600202.SH | B-HEAVY-B-600202 | NAME-HB-A, NAME-HB-B | RG-BEN-B | 6 | {"HEAVY-B": 6} | 是（按 1 批计源） |


## 三、未成交与再次出现的顺位（从原始记录保留）

**W2 窗口二**：
- 未成交终结：`SMP-W2-DISRUPT-O-0001` 10:01:00 O-0001 发6 余3（CANCELLED），释放 3 手 → LK-AW2-R
- 排队未回：`SMP-W2-DISRUPT-O-0003` 10:07:00 O-0003 V2 DAY 发2 成1 余1（PARTIALLY_FILLED），发单顺位 #3 / 同场所 #1 → LK-AW2-Q
- 执行/复办顺位：#1 10:01:00 AW2-RUN1=PARTIAL_FILL(成3/释3)；#2 10:05:00 AW2-RERUN-1=FILLED(成3/释0)
**W3 旧批臂**：09:45 `AW3-A-R1` IOC 3 手零成交撤单释放 → 09:50 `AW3-A-R2` 复用同锁成交 3；09:55 `AW3-B-R1` DAY 挂单（run 记录 NO_FILL）→ 10:20 买盘到达补撮合成交 2；14:55 末班扫描两条 TARGET_DONE 顺位均保留。

## 四、稽核排程的每类覆盖目标与评估

| 目标 | 类别 | 名称 | 要求 | 实际 | 结论 |
| --- | --- | --- | --- | --- | --- |
| TGT-SPLIT | CAT-EVT-SPLIT | 分场成交可溯源覆盖 | 成交≥2/场所≥2 | 成交2笔/4手；场所V1,V2；批次1；证据fill_chain,source_claim_recorded | ✅ 达成 |
| TGT-DISRUPT | CAT-EVT-DISRUPT | 市场扰动与顺位留痕覆盖 | 成交≥3 | 成交3笔/7手；场所V1,V2；批次2；证据fill_chain,open_queue,released_rerun,source_claim_recorded,unfilled_terminal | ✅ 达成 |
| TGT-SOURCE | CAT-EVT-SOURCE | 网名共源识别与批次对照覆盖 | 成交≥5/批次≥2 | 成交5笔/11手；场所V1,V2；批次2；证据fill_chain,released_rerun,second_batch_arm,shared_name_dedup,source_claim_recorded,unfilled_terminal | ✅ 达成 |


## 五、研究组准入（材料齐全才签发排程）

| 研究组 | 名称 | 角色 | 准入 | 缺失材料 |
| --- | --- | --- | --- | --- |
| RG-AUDIT-OK | 教研稽核一组（材料齐全·执行组） | EXECUTOR | ✅ 准入 | 材料齐全 |
| RG-REVIEW | 教研复核组（材料齐全·复核组） | REVIEW | ✅ 准入 | 材料齐全 |
| RG-AUDIT-LITE | 教研稽核二组（材料不齐·申请组） | APPLICANT | ❌ 拒绝 | sample_access_approval、replay_environment_attestation |


## 六、当天算力阈值与合格排程（路线 B，执行组 RG-AUDIT-OK）

| 任务 | 时刻 | 场段 | 槽 | 类型 | 案件 | 内容 |
| --- | --- | --- | --- | --- | --- | --- |
| TASK-W3-NEW-LAST | 14:50:00 | SEG-LAST | 3 | NEW_LATE | W3-NEW-SECOND | 晚来真第二批·末班验证回放（W3-NEW-SECOND） |
| TASK-STRESS | 14:56:00 | SEG-LAST | 3 | STRESS | 套件 | 真实样本压力回放（六案件基线两遍＋每案 3 遍重压） |
| TASK-W3-OLD-SHORT | 10:00:00 | SEG-M2 | 2 | SHARED_SHORT | W3-OLD-SHARED | 共用批最短回放：先锁定两名同批的履约事实（W3-OLD-SHARED） |
| TASK-W1-SPLIT | 11:35:00 | SEG-LUNCH | 2 | SAMPLE_REPLAY | W1-SPLIT | 窗口一分场成交溯源回放（W1-SPLIT） |
| TASK-W2-QUEUE | 14:05:00 | SEG-A2 | 2 | SAMPLE_REPLAY | W2-DISRUPT | 窗口二扰动与顺位回放（W2-DISRUPT） |

槽位账：阈值 24 = 固定承诺 12 + 已排任务 12（申报 12）；排程可行 = **是 ✅**。材料不齐组的同名排程被准入拦截：feasible=否 ❌。

路线 A 字面评估（`schedule_route_a_evaluation.json`）：feasible=否 ❌；任务 TASK-BEN-A-FULL（路线A：先排受益方甲各自完整运行（重排 HEAVY-A），需 6 槽）无可行场段；候选场段 ['SEG-M1', 'SEG-M2']，当前占用 {'SEG-M1': 4, 'SEG-M2': 2}；任务 TASK-BEN-B-FULL（路线A：先排受益方乙各自完整运行（重排 HEAVY-B），需 6 槽）无可行场段；候选场段 ['SEG-A1', 'SEG-A2']，当前占用 {'SEG-A1': 4, 'SEG-A2': 2}；当天算力需求超限：固定 12 槽 + 申报任务 24 槽 = 36 > 阈值 24

## 七、真实样本压力回放

模式：真实样本：每案件基线两遍状态摘要比对 + 每案 3 遍全新引擎压力重复；总事件步 80；全部通过 = **是 ✅**。
| 案件 | 事件步 | 成交笔 | 成交手 | 基线两遍一致 | 3 遍重压一致/零违规 | 基线耗时ms |
| --- | --- | --- | --- | --- | --- | --- |
| W1-SPLIT | 7 | 2 | 4 | ✅ | ✅ | 0.444 |
| W2-DISRUPT | 16 | 3 | 7 | ✅ | ✅ | 0.37 |
| W3-OLD-SHARED | 16 | 2 | 5 | ✅ | ✅ | 0.283 |
| W3-NEW-SECOND | 17 | 3 | 6 | ✅ | ✅ | 0.22 |
| HEAVY-A | 12 | 4 | 8 | ✅ | ✅ | 0.222 |
| HEAVY-B | 12 | 2 | 6 | ✅ | ✅ | 0.219 |


## 八、教研业务查询：哪项批次覆盖发布生效、哪笔异常须登记未达

查询时刻 15:00:00，牌号 600103.SH：
| 发布号 | 批次 | 版本 | 状态 | 生效时刻 | 覆盖发布 |
| --- | --- | --- | --- | --- | --- |
| REL-600103-OLD-V1 | B-AUD-600103-OLD | v1 | EFFECTIVE | 10:30:00 | 牌号 600103 旧共用批覆盖发布（NAME-ALPHA 与 NAME-BETA 同批别名） |
| REL-600103-NEW-V1 | B-AUD-600103-NEW | v1 | EFFECTIVE | 14:56:00 | 牌号 600103 晚来真第二批覆盖发布（仅末班 W3-NEW-SECOND 臂） |

网名解析：
| 臂 | 网名 | 履约解析批次 | 生效发布 | 独立来源 |
| --- | --- | --- | --- | --- |
| W3-OLD-SHARED | NAME-ALPHA | B-AUD-600103-OLD | REL-600103-OLD-V1 | 否 |
| W3-OLD-SHARED | NAME-BETA | B-AUD-600103-OLD | REL-600103-OLD-V1 | 否 |
| W3-NEW-SECOND | NAME-ALPHA | B-AUD-600103-OLD | REL-600103-OLD-V1 | 否 |
| W3-NEW-SECOND | NAME-BETA | B-AUD-600103-NEW | REL-600103-NEW-V1 | 是 |

驳回/未生效声称：
- `REL-600103-BETA-INDEP-CLAIM` [REJECTED] 名义发布请求：把 W3-OLD 臂 NAME-BETA 当作独立第二批 BETA-SRC

**须登记的未达异常：**
- `ANM-001` [MUST_REGISTER_UNMET/SOURCE_INDEPENDENCE_CLAIM_UNMET] W3 旧批臂「两个网名=两个独立来源」覆盖声称未达，须登记
  - 稽核类别 CAT-EVT-SOURCE 在 W3-OLD-SHARED 臂的名义目标「2 个独立批次来源」按履约链核验未达：NAME-ALPHA 与 NAME-BETA 两处成交同指 B-AUD-600103-OLD；10:20 第二网名后续成交 2 手（SMP-W3-OLD-SHARED-F-0002）只来自旧批。有效覆盖由名义 2 源缩窄为 1 共用批；该笔异常按规程登记未达，并由 W3-NEW-SECOND 真第二批末班回放补对照证据。
  - 证据：SMP-W3-OLD-SHARED-F-0001, SMP-W3-OLD-SHARED-F-0002, SMP-W3-OLD-SHARED-O-0001, SMP-W3-OLD-SHARED-O-0003, SMP-W3-OLD-SHARED-Q-C-AW3-CLAIMNEW, LK-AW3-A, LK-AW3-B, B-AUD-600103-OLD
- `ANM-002` [ADMISSION_BLOCK/RESEARCH_GROUP_ADMISSION_MISSING_MATERIAL] 研究组 RG-AUDIT-LITE 材料不齐，准入未通过
  - 缺少材料：练习盘样本调取审批、本地整段回放环境核验证明；按稽核排程准入规则不签发当天排程、不交付回放样本包，其补全材料后可在下一稽核日重新申请。
  - 证据：group:RG-AUDIT-LITE

查询结论：教研业务查询结论：牌号 600103 在当天 15:00 生效的批次覆盖发布有两项——REL-600103-OLD-V1（旧共用批，两个网名均为其别名）与 REL-600103-NEW-V1（晚来真第二批，仅末班臂）；把 W3-OLD 臂 NAME-BETA 当作独立第二批的发布请求 REL-600103-BETA-INDEP-CLAIM 已驳回、不生效；须登记未达的异常是 ANM-001（共源名义独立覆盖未达）。

## 九、交付一路与覆盖组数答案

**路线：交一路：先锁共用批最短回放，再把末班槽留给新增批验证与压力回放**
- 晚场裁决：按臂分别闭环：共源旧批的晚场工作可以用共源履约结果完成（同时登记『两名=两独立源』未达异常 ANM-001）；真正新增批的晚场工作不能借共源结果顶替，已由路线 B 的末班任务真实跑出独立批成交。
- 牌号 600103.SH 已核后：可声称 **2 个受益组履约覆盖**（RG-BEN-A, RG-BEN-B），但来源独立性只对应 **1 个共用批**（B-AUD-600103-OLD）。
- 复核材料交接：output/audit/source_materials/manifest.json 等 （供 RG-REVIEW 独立重放复核）。

## 十、产物与复现入口

```bash
python3 run_audit.py                      # 跑稽核套件并生成 output/audit/ 全部产物
python3 run_audit.py query                # 教研业务查询（生效发布/未达异常）
python3 run_audit.py sample --id SMP-W3-OLD-SHARED-F-0002   # 取回单笔履约样本
python3 run_audit.py replay --case W3-NEW-SECOND            # 按案件独立重放
python3 baseline_checks/match.py && python3 baseline_checks/aliases.py
python3 baseline_checks/common_batch_audit.py
python3 -m unittest discover -s tests -v
```
