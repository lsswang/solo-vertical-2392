"""借券核定间 + 模拟卖单台（仅假行情、本地回放）。

公共入口：
- ``build_results()``：构建并回放全部 6 个基础剧情，返回 ScenarioResult 列表；
- ``run_demo``（run_demo.py）：生成控制台报告与 output/report.{json,md}；
- ``lending_desk.audit`` / ``run_audit.py``：稽核排程层——三家窗口真实样本、
  网名共源对照、每类覆盖目标、研究组准入、同日算力槽阈值、压力回放、
  批次覆盖发布查询与未达异常登记，产物在 output/audit/；
- ``python3 -m unittest discover -s tests``：运行不变量、剧情与稽核排程断言。
"""

from .engine import Auditor, Simulation, run_scenario
from .model import LOT_SIZE, Event, EventType, P, T, clock, yuan
from .scenarios import SPECS, build_results

from .audit import (
    COVERAGE_TARGETS,
    DAY_REPLAY_SLOT_THRESHOLD,
    AuditSampleStore,
    AuditSuite,
    AnomalyRegister,
    CoverageTarget,
    ReleaseRegistry,
    ResearchGroup,
    build_audit_package,
    build_package,
    compare_common_source,
    plan_route,
    run_audit_suite,
    run_case,
)

__all__ = [
    "Auditor", "Simulation", "run_scenario", "LOT_SIZE",
    "Event", "EventType", "P", "T", "clock", "yuan",
    "SPECS", "build_results",
    "COVERAGE_TARGETS", "DAY_REPLAY_SLOT_THRESHOLD",
    "CoverageTarget", "ResearchGroup", "AuditSampleStore", "AuditSuite",
    "ReleaseRegistry", "AnomalyRegister",
    "run_case", "run_audit_suite", "build_package", "build_audit_package",
    "compare_common_source", "plan_route",
]
