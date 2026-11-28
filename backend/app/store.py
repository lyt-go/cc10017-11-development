"""内存数据仓库：给每个业务模块准备一份可筛选、可流转的示例数据。

真实项目里这里会换成数据库访问层；当前实现只依赖标准库，保证克隆下来就能起。
"""
from __future__ import annotations

from threading import RLock
from typing import Any

from app.seed import SEED_ROWS

# 18 个基础业务模块。复验取样单是土样—试验之间的流程单据，
# 单独存放在 retest_sample_order 表中，不改变基础模块的数量和看板口径。
CORE_MODULES = {
    "project_register", "borehole_record", "stratum_layer", "soil_sample",
    "lab_test", "in_situ_test", "rock_sample", "groundwater_obs",
    "drilling_log", "survey_point", "profile_section", "bearing_capacity",
    "seismic_survey", "parameter_stat", "survey_report", "quality_check",
    "equipment_calib", "data_archive",
}


class Store:
    def __init__(self) -> None:
        self._tables: dict[str, list[dict[str, Any]]] = {
            name: [dict(row) for row in rows] for name, rows in SEED_ROWS.items()
        }
        # 发样、耗样必须串行判断“最后一份封存样”，内存仓库用一把可重入锁兜底。
        self.lock = RLock()

    def module_names(self) -> list[str]:
        """只返回 18 个基础业务模块；流程单据不混入模块看板。"""
        return sorted(name for name in self._tables if name in CORE_MODULES)

    def reset(self) -> None:
        """测试或演示前恢复到种子数据。"""
        with self.lock:
            self._tables = {
                name: [dict(row) for row in rows] for name, rows in SEED_ROWS.items()
            }

    def rows(self, module: str) -> list[dict[str, Any]]:
        return self._tables.setdefault(module, [])

    def find(self, module: str, entry_id: int) -> dict[str, Any] | None:
        for row in self.rows(module):
            if int(row.get("id", 0)) == entry_id:
                return row
        return None

    def overview(self) -> dict[str, object]:
        modules: list[dict[str, object]] = []
        for name in self.module_names():
            rows = self.rows(name)
            modules.append({
                "name": name,
                "created": len(rows),
                "pending": sum(1 for row in rows if row.get("pending")),
                "abnormal": sum(1 for row in rows if row.get("abnormal")),
            })
        cards = [
            {"label": "业务模块", "value": len(modules)},
            {"label": "今日新增", "value": sum(int(item["created"]) for item in modules)},
            {"label": "待处理", "value": sum(int(item["pending"]) for item in modules)},
            {"label": "异常量", "value": sum(int(item["abnormal"]) for item in modules)},
        ]
        return {"cards": cards, "modules": modules}


store = Store()
