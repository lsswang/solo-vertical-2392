# 稽核排程（路线 ROUTE-B-SHARED-SHORT-FIRST-LAST-NEW）

执行研究组：**RG-AUDIT-OK**（准入=通过）；当天算力阈值 **24 槽**；固定沉重承诺占用 **12 槽**；已排任务 12 槽；合计落槽 **24/24**；排程结论：**合格可行 ✅**。

## 场段槽位占用（固定事实先占，任务贪心落最早可行段）
| 场段 | 容量槽 | 已占槽 | 不超容 | 余量 |
| --- | --- | --- | --- | --- |
| SEG-M1 | 4 | 4 | ✅ | 满 |
| SEG-M2 | 4 | 4 | ✅ | 满 |
| SEG-LUNCH | 2 | 2 | ✅ | 满 |
| SEG-A1 | 4 | 4 | ✅ | 满 |
| SEG-A2 | 4 | 4 | ✅ | 满 |
| SEG-LAST | 6 | 6 | ✅ | 满 |

## 固定事实：两家受益方合法沉重场段承诺（只降可用槽，不计覆盖）
| 承诺 | 受益方 | 真实回放案件 | 槽 | 跨段占用 | 场段窗口 |
| --- | --- | --- | --- | --- | --- |
| FIX-HEAVY-A | 受益方甲 | HEAVY-A | 6 | {"SEG-M1": 4, "SEG-M2": 2} | 09:00:00-11:30:00 |
| FIX-HEAVY-B | 受益方乙 | HEAVY-B | 6 | {"SEG-A1": 4, "SEG-A2": 2} | 13:00:00-14:45:00 |

## 排定任务（交付路线 B）
| 任务 | 计划时刻 | 场段 | 槽 | 类型 | 覆盖类别 | 案件 | 内容 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| TASK-W3-NEW-LAST | 14:50:00 | SEG-LAST | 3 | NEW_LATE | CAT-EVT-SOURCE | W3-NEW-SECOND | 晚来真第二批·末班验证回放（W3-NEW-SECOND） |
| TASK-STRESS | 14:56:00 | SEG-LAST | 3 | STRESS | CAT-EVT-STRESS | — | 真实样本压力回放（六案件基线两遍＋每案 3 遍重压） |
| TASK-W3-OLD-SHORT | 10:00:00 | SEG-M2 | 2 | SHARED_SHORT | CAT-EVT-SOURCE | W3-OLD-SHARED | 共用批最短回放：先锁定两名同批的履约事实（W3-OLD-SHARED） |
| TASK-W1-SPLIT | 11:35:00 | SEG-LUNCH | 2 | SAMPLE_REPLAY | CAT-EVT-SPLIT | W1-SPLIT | 窗口一分场成交溯源回放（W1-SPLIT） |
| TASK-W2-QUEUE | 14:05:00 | SEG-A2 | 2 | SAMPLE_REPLAY | CAT-EVT-DISRUPT | W2-DISRUPT | 窗口二扰动与顺位回放（W2-DISRUPT） |

## 排程说明
- 路线 B 交付逻辑：10:00 最早可用段 M2 先跑共用批最短回放锁定共源事实；W1/W2 依次填入午间 LUNCH 与 A2；14:45 末班 SEG-LAST 6 槽恰好容纳真第二批验证(3)与压力回放(3)。
- 固定承诺只降低可用槽（24→12），不改变任何覆盖计数。
